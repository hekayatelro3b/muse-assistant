# Muse build — personal AI assistant (test deployment)

Python standard library only. Runs with `python3 -m app.server` on `$PORT`.

Entry is protected: only paths under `APP_PATH` respond, and that page asks for
`PASSCODE` before the chat UI loads. Model providers are configured with
`GROQ_API_KEY` / `GEMINI_API_KEY` and `DEFAULT_PROVIDER`.
