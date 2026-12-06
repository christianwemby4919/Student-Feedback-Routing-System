# Student Feedback Routing System

**Project 27**  
**Christian De vera**

Flutter Web, a Python API, and SQLite. The portal covers feedback submission, office routing, acknowledgement, response, closure, reminders, escalation, and delivery recovery. Demo notifications are simulated and stored as audit events.

## Run in Visual Studio Code on Windows

1. Extract the ZIP, then open the folder that contains this README using **File → Open Folder**.
2. Open **Terminal → New Terminal**. Provision one set of local accounts.

   ```powershell
   py -3 backend/server.py --setup-demo
   ```

   Keep the printed passwords privately. Run this command once. If a local password is lost, use a different accounts filename with `--accounts` both when provisioning and when starting the server.
3. In the same terminal run:

   ```powershell
   py -3 backend/server.py --demo-controls
   ```

4. Open **http://127.0.0.1:8097** in Chrome or Edge. The ZIP includes the compiled Flutter Web release.
5. When finished, press **Ctrl+C** in the terminal. Restarting preserves feedback in `backend/feedback.db`. To reopen the portal, start the server again. Closing the Flutter page ends that browser's in-memory session.

The project expects Python 3.10 or newer and a browser. Flutter SDK is needed for source changes and rebuilding. Open the parent folder in VS Code so its tasks and extension recommendations load. The local server binds to loopback.

## Demo accounts

| Username | Role and scope |
|---|---|
| student, student2 | Each can submit and read their own records. |
| academic | Academic Office queue and status updates. |
| facilities | Facilities Office queue and status updates. |
| services | Student Services queue and status updates. |
| reviewer | Read-only Academic Office queue. |
| admin | All cases, audit activity, manual delivery resolution. |

Use separate browser profiles or sign out between roles. Submit fictional feedback. Academic routes to Academic Office, Facilities routes to Facilities Office, and Services routes to Student Services. The office acknowledges, responds, and closes. The student opens the same case to read the office response and history.

Signed-in dashboards refresh automatically every five seconds and when a workspace tab is selected. New feedback appears in the assigned office's queue and the administrator's queue; other offices only see their own categories. Students see updated status and replies in My feedback. Refresh remains available for an immediate check.

To check this workflow with a disposable database and temporary test accounts, run `py -3 tools/test_feedback_flow.py`. This uses only Python's standard library and leaves existing feedback and accounts unchanged.

## Rebuild the frontend

```powershell
cd frontend
flutter pub get
flutter build web --release --no-web-resources-cdn
cd ..
py -3 backend/server.py --demo-controls
```

The app and API share the same origin. The backend serves `/api/health` and `frontend/build/web`. In Linux/macOS substitute `python3` for `py -3`. Source dependencies require the Flutter SDK and its usual package access for fresh installations.

## Local HTTPS and recovery

For Week 14, provision a locally trusted certificate for `localhost` and `127.0.0.1` with your approved tool. Start the same backend with `--cert path/to/cert.pem --key path/to/key.pem`. Then use **https://127.0.0.1:8097** and verify trust in the browser. Keep private keys, hashed account configuration, and database files outside version control. A sample configuration is under `backend/accounts.example.json`.

The worker checks every two seconds. The default demonstration thresholds are 30 seconds for a reminder and 60 seconds for escalation. Normal delivery succeeds on attempt one, the temporary scenario on attempt two, and the permanent scenario enters manual review after attempt three. The administrator can resolve the delivery from the case list. Set `P27_DEMO_REMINDER` and `P27_DEMO_ESCALATION` before startup to speed up a controlled demonstration. Start without `--demo-controls` to hide failure injection and use default service timings.

For a safe backup, stop the server before copying the database or use the SQLite backup API while it runs. Restore by stopping the server, restoring the selected snapshot to an alternate path with `--db`, starting the matching build, and running health and workflow checks before switching to it.

## Repeat the API verification

Use a Python environment with `psutil` and put the `openssl` command on PATH. From the project root, run `py -3 tools/verify.py`. It starts its own test server on port 18097, creates temporary accounts and a disposable SQLite database, and writes observations to `local_verification`.

## Project records

- `docs/openapi.json` is the API contract.
- `docs/TECHNICAL_GUIDE.md` covers data flow, limitations, and maintenance.
- The separate weekly evidence package distinguishes prototype verification from the student's own contribution, approved UAT, and defense.
- This is an AI-assisted continuation of the earlier Week 13 prototype. Confirm which kinds of AI assistance your instructor permits.
