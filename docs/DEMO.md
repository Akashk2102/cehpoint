# Demo video script (5 to 7 minutes)

This file is not part of the release zip.

## Before recording

- Use a fresh folder and run steps 1 to 4 of the README once, so Docker has its downloads ready. Then run
  `docker compose down --volumes` and delete the folder. In the video say: "Docker already has its
  downloads here. The first build on a clean computer takes a few minutes longer."
- Open two terminals with a large font, and a browser window at 100% zoom.
- `setup.ps1` and `.env` show your password. That is fine for this throwaway installation, which you delete
  afterwards. Never show the sign-in of a hosted service.
- In a second copy of the folder, or before you start, run the tests once with
  `docker compose run --rm tests`, so the test image is already built.

## 1. Install from the zip (0:00 to 1:15)

| Do | Say |
| --- | --- |
| Show `agent-memory-service-v1.0.0.zip`. Extract it and open a terminal in the folder. | "This is a memory for AI agents. It remembers facts about a person, lets old ones fade, and can forget a person completely. I will install it using only the README." |
| Run `powershell -ExecutionPolicy Bypass -File setup.ps1` | "Setup creates random secrets and my sign-in. Nothing secret is in the zip." |
| Run `docker compose up --build --detach --wait api scheduler`. Cut the wait. | "One command builds and starts the database, the service and the scheduler." |
| Run `docker compose run --rm api python -m scripts.seed` | "Twenty invented people and 597 events." |

## 2. The Admin Console (1:15 to 3:00)

| Do | Say |
| --- | --- |
| Open `http://localhost:8000` and sign in. | "The console needs a sign-in, and agents need their own API keys." |
| **Retention and jobs:** show the limits. Run **decay**, then **consolidation**. | "Each category has its own limit. Decay weakens old memories, and consolidation merges them. The originals stay linked." |
| **People and memories:** open `client-020`. | "Every event is here with its category, age and strength, and the summaries made from them." |
| **Recall debugger:** person `client-020`, question "Which language does the client prefer?". Recall. Then move the meaning slider down and recency up, and recall again. | "Every result shows why it was chosen: meaning, recency, importance and strength. When I change the weights, the order changes." |
| **Agent API keys:** create a key named `billing-bot`. Show that it is displayed once. Revoke it. | "Only a salted hash is stored. A revoked key stops working at once." |
| **How memory works and guarantees:** scroll slowly. | "This explains the rules in plain English, and what is not guaranteed." |

## 3. The sample agent (3:00 to 4:00)

| Do | Say |
| --- | --- |
| **Sample agent chat:** click the example messages from top to bottom. | "Over several visits this customer changes from English to Hindi, and gets a new phone number." |
| Point at the last answers and the memories beside them. | "The agent answers with the new language and number. The old facts are kept, but marked as replaced." |

## 4. Erasure (4:00 to 5:15)

| Do | Say |
| --- | --- |
| **Erasure and certificates:** enter `demo-client`, click **Check what would be deleted**, type `demo-client` again and click **Erase permanently**. | "Under the DPDP Act a person can ask to be forgotten. This deletes their events, embeddings, summaries and links in one transaction." |
| Show the certificate: counts, fingerprint, hash. | "The certificate proves what was deleted without naming the person." |
| Point at the recall check below it. | "Recall now finds nothing." |
| **Audit log:** show the erasure entry. | "The log keeps who did it and when, but nothing about the person." |

## 5. Tests and evaluation (5:15 to 6:30)

| Do | Say |
| --- | --- |
| Run `docker compose run --rm tests`. Cut to the last line. | "The tests run against a real PostgreSQL database." |
| Run `docker compose run --rm evaluate`. Cut the wait. Show the table by sessions. | "With 1, 5 and 20 past sessions, I compare recall with and without decay. Recognising newer facts brings the gain. Decay itself costs two questions out of 160, and consolidation leaves 27% fewer memories." |
| Show the last section of the README. | "The known limits are written down. Thank you for watching." |

## After recording

Run the command under **Uninstall** in the README and delete the folder.
