# LegalOne AI — Complete MVP Setup Guide

## Project Structure
```
legalOne/
├── backend/
│   ├── main.py              ← FastAPI server (Gemini AI + bias scoring)
│   ├── requirements.txt     ← Python dependencies
│   ├── .env                 ← Your API keys (never commit this)
│   └── Dockerfile           ← For Google Cloud Run deployment
└── frontend/
    └── index.html           ← Complete single-file frontend app
```

---

## Step 1 — Get your API keys (10 minutes)

### Gemini API Key
1. Go to https://aistudio.google.com/app/apikey
2. Click "Create API key"
3. Copy the key

### Firebase Setup
1. Go to https://console.firebase.google.com
2. Click "Add project" → name it "legalOne-ai"
3. Go to Authentication → Sign-in method → Enable "Email/Password"
4. Go to Firestore Database → Create database → Start in test mode
5. Go to Project Settings (gear icon) → Your apps → Add app (Web)
6. Copy the firebaseConfig object

---

## Step 2 — Configure the backend (2 minutes)

Edit `backend/.env`:
```
GEMINI_API_KEY=paste_your_gemini_key_here
```

---

## Step 3 — Configure the frontend (2 minutes)

Open `frontend/index.html`, find this block near the top:
```javascript
const firebaseConfig = {
  apiKey:            "YOUR_API_KEY",
  authDomain:        "YOUR_PROJECT.firebaseapp.com",
  projectId:         "YOUR_PROJECT_ID",
  storageBucket:     "YOUR_PROJECT.appspot.com",
  messagingSenderId: "YOUR_SENDER_ID",
  appId:             "YOUR_APP_ID"
};
```
Replace all `YOUR_*` values with your Firebase config values.

---

## Step 4 — Run locally (3 minutes)

### Start the backend
```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

The API will be live at: http://localhost:8000
Test it: http://localhost:8000/docs (Swagger UI auto-generated)

### Open the frontend
Just open `frontend/index.html` in your browser.
Or serve it locally:
```bash
cd frontend
python -m http.server 3000
# Open http://localhost:3000
```

---

## Step 5 — Test the full flow

1. Open the frontend in browser
2. Click "Load Demo Account" to skip Firebase for now
3. Go to Analyser tab
4. Click "Denied · Bihar" chip to load sample case
5. Click "Analyse for Bias"
6. You should see a real Gemini-generated explanation + bias score

---

## Step 6 — Deploy to Google Cloud (30 minutes)

### Deploy backend to Cloud Run
```bash
cd backend

# Install Google Cloud CLI first: https://cloud.google.com/sdk/docs/install

# Login and set project
gcloud auth login
gcloud config set project YOUR_PROJECT_ID

# Deploy (builds Docker image automatically)
gcloud run deploy legalOne-api \
  --source . \
  --region asia-south1 \
  --allow-unauthenticated \
  --set-env-vars GEMINI_API_KEY=your_key_here

# Copy the URL it gives you, e.g.:
# https://legalOne-api-xxxx-el.a.run.app
```

### Update frontend API URL
In `frontend/index.html`, find this line near the bottom:
```javascript
const API = 'http://localhost:8000';
```
Change it to your Cloud Run URL:
```javascript
const API = 'https://legalOne-api-xxxx-el.a.run.app';
```

### Deploy frontend to Firebase Hosting
```bash
# Install Firebase CLI
npm install -g firebase-tools
firebase login

cd frontend
firebase init hosting
# Select your project
# Public directory: . (current folder)
# Single page app: No

firebase deploy
# Your app is live at: https://YOUR_PROJECT.web.app
```

---

## API Endpoints Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Health check |
| GET | `/health` | Status check |
| POST | `/analyse` | Full case bias analysis |
| POST | `/simulate` | What-if probability simulation |
| GET | `/dashboard/stats` | State-level statistics |

### POST /analyse — Request body
```json
{
  "text": "In the matter of State vs. Ramesh Kumar...",
  "state": "bihar",
  "offence": "ipc302",
  "lawyer": false,
  "prior_record": true
}
```

### POST /analyse — Response
```json
{
  "case_name": "State vs. Ramesh Kumar",
  "outcome": "denied",
  "bias_score": 74,
  "bias_level": "high",
  "verdict_icon": "🚨",
  "verdict_level": "HIGH BIAS DETECTED",
  "verdict_message": "...",
  "explanation": "Gemini-generated plain language explanation...",
  "factors": [{"name": "Legal representation", "val": 88}, ...],
  "district_rate": 43,
  "national_rate": 61,
  "regional_bias": "+28%",
  "repr_bias": "2.4×",
  "similar_cases": [...]
}
```

---

## Firestore Data Structure

Each analysis saved as a document in `analyses` collection:
```json
{
  "uid": "firebase_user_id",
  "name": "State vs. Ramesh Kumar",
  "outcome": "denied",
  "score": 74,
  "state": "Bihar",
  "bias_level": "high",
  "createdAt": "timestamp"
}
```

Firestore security rule (add in Firebase Console → Firestore → Rules):
```
rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    match /analyses/{doc} {
      allow read, write: if request.auth != null && request.auth.uid == resource.data.uid;
      allow create: if request.auth != null;
    }
  }
}
```

---

## Common Issues & Fixes

| Problem | Fix |
|---------|-----|
| CORS error in browser | Backend CORS is already set to `*`. If still failing, check the API URL in index.html |
| Gemini API error | Check your API key in `.env`. Make sure billing is enabled on Google Cloud |
| Firebase auth not working | Make sure Email/Password is enabled in Firebase Console → Authentication |
| Firestore permission denied | Add the security rules above in Firebase Console |
| Cloud Run cold start slow | First request takes ~3s. Add `--min-instances 1` to gcloud deploy command |

---

## What's Built vs What Comes Next

### ✅ Built in this MVP
- Firebase Email/Password authentication
- Full multi-page UI (Dashboard, Analyser, History, Profile)
- FastAPI backend with Gemini AI integration
- Rule-based bias scoring (state rates + representation + prior record)
- Case saving to Firestore
- What-if simulator
- Cloud Run deployment ready

### 🔜 Week 2 additions (ML upgrade)
- Replace rule-based bias_score() with trained XGBoost model
- Add SHAP explainability (replaces static factor weights with real ML attribution)
- Add sentence-BERT embeddings for better similar case retrieval
- Indian Kanoon data scraper for real training data

---

## SDG 16 Pitch Points

When presenting to Google judges, emphasise:
- **SDG 16.3** — Promote access to justice for all
- Problem: 43% bail grant rate in Bihar vs 71% in Kerala — same offence, 28% gap
- Solution: AI transparency tool that makes this disparity visible and actionable
- Impact: Advocates can use bias data directly in bail arguments
- Scale: Covers 8 states, expandable to all 36 with more data
- Tech: Built on Google Cloud Run + Gemini API + Firebase (all Google products)
