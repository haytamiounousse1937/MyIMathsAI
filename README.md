# MyiMaths AI Assistant

Desktop helper that logs in to MyiMaths (two-stage login) with Playwright. Later phases add
homework detection, AI solutions (Anthropic (Claude) + SymPy verification) and an answer-review screen.

**Status:** login (2 stages), assignment list, and AI solving with SymPy verification are working in code.
Answers are shown for you to review and enter yourself - the program never types or submits anything.

Design rules: no secrets in logs/UI, no CAPTCHA/MFA bypass (the app waits for *you*),
and nothing is ever submitted automatically – you review and submit yourself.

---

## 1. Install (Windows + VS Code)

1. Install **Python 3.11 or 3.12** from python.org. Tick **"Add python.exe to PATH"**.
2. Install **VS Code** and its *Python* extension.
3. Unzip this project, then in VS Code: **File → Open Folder…** → `myimaths_ai_assistant`.
4. Open a terminal: **Terminal → New Terminal** (PowerShell) and run:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
copy .env.example .env
```

If PowerShell blocks activation, run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` and activate again.

5. VS Code: **Ctrl+Shift+P → "Python: Select Interpreter"** → choose the one in `.venv`.

## 2. Fill in `.env` (optional)

Open `.env`. Usernames may go there for convenience. **Leave passwords empty** – the app will ask
for them in a masked box each time. `.env` is git-ignored; never share it.

## 3. Inspect the real login pages (required)

Nothing about MyiMaths is guessed. Run:

```powershell
python tools/inspect_site.py https://www.myimaths.com
```

On every page of the login journey (stage 1 page, stage 2 page, dashboard):
1. In the terminal press **Enter** *before typing anything* → screenshot + field list saved to `inspection/`.
2. Log in manually in the browser window (you complete any CAPTCHA/MFA yourself).
3. Press Enter again on the next page. Type `q` when done.

Then send me (blur anything personal first): the `.png` and `.json` files, what each stage asks for,
and whether a CAPTCHA / verification code appears. I will fill in `config/site_config.json` with you.

## 4. Test login in the terminal (before the GUI)

```powershell
python tools/test_login.py
```

## 5. Run the app

```powershell
python main.py
```
Click **Connect to MyiMaths**. If the config is not filled in, the Activity log lists exactly what is missing.

## How the config works

`config/site_config.json` describes each login stage: fields (`selector` + which credential goes in),
submit button, a `success` condition (URL contains / element visible …), optional `failure`
selectors (error messages) and optional `before` steps (e.g. click a cookie button). If a CAPTCHA or
verification step appears, the app pauses (up to `human_seconds`) so you can complete it yourself.

## Project layout

```
main.py                 start the GUI
app/auth.py             configurable multi-stage login engine
app/browser.py          Playwright in a background thread
app/gui.py              CustomTkinter interface
app/config.py           loads/validates site_config.json
app/credentials.py      in-memory credential handling
app/logger.py           logging with secret redaction
tools/inspect_site.py   find real selectors safely
tools/test_login.py     terminal login test
```

## Troubleshooting

* *"Executable doesn't exist"* → run `playwright install chromium`.
* Logs are in `logs/app.log` (passwords are redacted).
* Only use this on your own account, and check your school's rules on homework help.


## Using the AI solver

**Free option (default): Google Gemini.**
1. Go to aistudio.google.com, sign in with a Google account, click **Get API key → Create API key**, copy it.
2. In `.env`:  `GEMINI_API_KEY=your-key`  (restart the app after editing).
3. `python main.py` -> **Connect to MyiMaths** (the browser window stays open).
4. In that browser window open a homework question and scroll so it is fully visible.
5. In the app open **Solver** -> **Solve what's on screen**.
6. Read the steps, check the badge, and type the answer into MyiMaths yourself (**Copy** helps).

Optional paid alternative: set `ANTHROPIC_API_KEY` (console.anthropic.com) and choose **claude** in **Settings**.

Badges: **High** = SymPy re-derived the same answer. **Medium** = AI only / partly checked.
**Low** = SymPy disagrees or the AI is unsure - do not trust it. **Needs diagram** = the question depends on a
picture/data it could not read.

Notes: free tiers have rate limits and Google's terms for free-tier data use can differ from paid use -
check them. The screenshot and page text (which may show your name) are sent to the provider; close other tabs
first. If the model name stops working the app automatically tries fallbacks and logs which one worked; you can also type a current name in Settings (see Google AI Studio's model list).


## Make a Windows app (.exe)

1. Open the project in VS Code, open a terminal, run `build_exe.bat` (takes a few minutes).
2. Your app is in `dist\MyiMathsAI\MyiMathsAI.exe`. Keep the whole `MyiMathsAI` folder together
   (copy the folder anywhere, make a desktop shortcut to the .exe).
3. Your settings live NEXT TO the exe: `dist\MyiMathsAI\.env` (API key) and `dist\MyiMathsAI\config\site_config.json`.
4. The app uses Microsoft Edge (already installed on Windows), so no browser download is needed.
5. If the exe closes immediately or misbehaves, run `build_exe.bat console` to see the error text,
   and check `dist\MyiMathsAI\logs\app.log`.

Windows SmartScreen / antivirus may warn about an unsigned app you built yourself ("More info" -> "Run anyway").
Never share the folder with your `.env` inside - it contains your API key.
