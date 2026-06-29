# Playwright Gemini Visual QA Agent Prototype

A prototype for a visual QA testing script using Gemini models and Playwright. The script captures browser screenshots, maps element coordinates from Gemini's vision responses to viewport pixels, and executes browser interactions based on natural language inputs.

---

## Features

* **Visual Grounding:** Uses Gemini's vision capabilities to analyze screenshots and identify coordinates for interactive elements.
* **Coordinate Translation:** Scales normalized coordinates (0-1000) returned by the model to match the active browser viewport (1024x768) in Playwright.
* **Visual Logging:** Saves screenshots of each step and draws target markers at execution coordinates using Pillow.
* **Model Fallback Sequence:** Iterates through a sequence of Gemini models (gemini-2.5-flash, gemini-3.5-flash, gemini-2.0-flash) with a retry loop to handle rate limit errors (429/503).
* **Assertion Layer:** Compares the model's reported completion status and browser URL values to verify if test goals are met.


---

## Project Structure

```text
gemini-qa-agent/
├── agent_prototype.py    # Autonomous execution loop with fallback and Playwright controls
├── architecture.md       # Visual architecture block diagram and sequence flow
├── logs/                 # Visual test run logs grouped by timestamped run directories
├── requirements.txt      # Project dependencies
└── README.md             # Project documentation
```

---

## Getting Started

### 1. Prerequisites
Ensure you have **Python 3.10+** installed.

### 2. Installation
Install the required dependencies:
```bash
pip install playwright google-genai pillow
```

Install the Playwright browser binaries:
```bash
playwright install chromium
```

### 3. Configuration
Set your Gemini API key in your terminal environment before execution:

* **PowerShell:**
  ```powershell
  $env:GEMINI_API_KEY="your_api_key_here"
  ```
* **Command Prompt:**
  ```cmd
  set GEMINI_API_KEY="your_api_key_here"
  ```
* **Bash:**
  ```bash
  export GEMINI_API_KEY="your_api_key_here"
  ```

### 4. Running the Agent
Run the prototype script to start the autonomous testing loop:
```bash
python agent_prototype.py
```

---

## How It Works

1. **Capture:** The agent takes a raw PNG screenshot of the current browser state.
2. **Analyze:** The screenshot is sent to Gemini alongside the overall natural language goal.
3. **Plan:** The model plans the next logical action (click, type, wait, or done) and computes element coordinates.
4. **Annotate:** The script logs the action and saves a visual crosshair showing the target coordinates.
5. **Execute:** The Playwright action is performed, and the loop repeats until the goal is achieved and verified.
