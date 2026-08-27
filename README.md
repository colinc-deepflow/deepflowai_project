# DeepflowAI - Complete Business Automation System

An AI-powered client intake and project management system for trade businesses, consisting of 4 interconnected applications.

## System Overview

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────────────┐
│ Marketing       │     │ Webhook Server  │     │ Command Centre          │
│ Website         │────►│ (AI Processing) │────►│ Dashboard               │
│ Port: 3000      │     │ Port: 5678      │     │ Ports: 3001 (UI) / 5000 │
└─────────────────┘     └─────────────────┘     └─────────────────────────┘
                                                           │
                        ┌─────────────────┐                │
                        │ Content Engine  │◄───────────────┘
                        │ (Social Media)  │
                        │ Port: 3002      │
                        └─────────────────┘
                                │
                    ┌───────────┴───────────┐
                    │   LOCAL LLM (Ollama)  │
                    │   Port: 11434         │
                    └───────────────────────┘
```

## Projects

| Project | Purpose | Port(s) |
|---------|---------|---------|
| **Marketing Website** | Client intake form, AI demo | 3000 |
| **Webhook Server** | Processes forms, generates AI documents | 5678 |
| **Command Centre** | Project management dashboard with AI agents | 3001 / 5000 |
| **Content Engine** | Automated social media content | 3002 |

## Quick Start (Development)

```bash
# 1. Start Ollama (local LLM)
ollama serve

# 2. Dashboard Backend (Terminal 1)
cd command-centre/server
npm install
node index.js

# 3. Dashboard Frontend (Terminal 2)
cd command-centre/client
npm install
npm run dev

# 4. Webhook Server (Terminal 3)
cd webhook-server
npm install
node server.js

# 5. Marketing Website (Terminal 4)
cd marketing-website
npm install
npm run dev

# 6. Content Engine (Terminal 5)
cd content-engine
npm install
node server/index.js
```

## Local Deployment Guide

**For deploying to a local server with self-hosted LLMs, see:**

### [LOCAL_DEPLOYMENT_GUIDE.md](LOCAL_DEPLOYMENT_GUIDE.md)

This comprehensive guide covers:
- Setting up Ollama (local LLM to replace Claude/Gemini)
- Installing and configuring all 4 projects
- Network configuration
- PM2 process management for production
- Troubleshooting

## Configuration

Each project has a `.env.example` file. Copy to `.env` and configure:

```bash
# Command Centre Server
cp command-centre/server/.env.example command-centre/server/.env

# Command Centre Client
cp command-centre/client/.env.example command-centre/client/.env

# Webhook Server
cp webhook-server/.env.example webhook-server/.env

# Marketing Website
cp marketing-website/.env.example marketing-website/.env.local

# Content Engine
cp content-engine/.env.example content-engine/.env
```

## AI Provider Options

All projects support multiple AI providers:

| Provider | Type | Cost | Setup |
|----------|------|------|-------|
| **Ollama** | Local | Free | Install Ollama, pull models |
| Claude | Cloud | Pay per use | Anthropic API key |
| Gemini | Cloud | Free tier available | Google API key |

**Recommended for self-hosted:** Set `AI_PROVIDER=ollama` in all `.env` files.

## Data Flow

1. Client fills form on **Marketing Website**
2. Form sent to **Webhook Server**
3. Webhook generates AI documents (using local LLM)
4. Project created in **Command Centre Dashboard**
5. AI agents analyze and prioritize projects
6. **Content Engine** generates social media content

## Tech Stack

- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS
- **Backend:** Node.js, Express.js
- **AI:** Ollama (local) / Claude / Gemini
- **Database:** JSON files (or Google Sheets)

## Support

For deployment help, see [LOCAL_DEPLOYMENT_GUIDE.md](LOCAL_DEPLOYMENT_GUIDE.md)

---

Built for trade businesses by DeepflowAI
