import os
import json
import asyncio
from datetime import datetime
from playwright.async_api import async_playwright
from google import genai
from PIL import Image, ImageDraw
import io
from pydantic import BaseModel, Field
from typing import List, Optional

# 1. Define Structured Output Schema
# This ensures that Gemini always returns a structured JSON matching this schema.
class AgentAction(BaseModel):
    reason: str = Field(description="Explanation of why this action is chosen.")
    action: str = Field(description="Action to take. Must be one of: 'click', 'type', 'wait', 'done'")
    target: str = Field(description="The UI element name being targeted.")
    click_coords: Optional[List[int]] = Field(default=None, description="The [x, y] coordinates to click, if action is click or type. Must be a list of 2 integers.")
    text_to_type: Optional[str] = Field(default=None, description="The text string to type, if action is type.")

# 2. Initialize Gemini API Client
API_KEY = os.environ.get("GEMINI_API_KEY")
if not API_KEY:
    raise ValueError("[!] Error: GEMINI_API_KEY environment variable is not set. Please configure it.")

client = genai.Client(api_key=API_KEY)

async def execute_agent_loop(page, goal: str, max_steps: int = 3, run_dir: str = "logs") -> bool:
    """
    Runs an autonomous execution loop where the Gemini Agent plans actions,
    injects clicks/keys using Playwright, captures new state, and repeats.
    Returns True if the goal is achieved and verified, False otherwise.
    """
    success = False
    for step in range(1, max_steps + 1):
        print(f"\n=================== STEP {step} ===================")
        
        # A. Capture current browser viewport screenshot
        screenshot_bytes = await page.screenshot(type="png")
        image = Image.open(io.BytesIO(screenshot_bytes))
        
        # Save raw state screenshot for visual logging
        os.makedirs(run_dir, exist_ok=True)
        raw_filepath = f"{run_dir}/step_{step}_state.png"
        image.save(raw_filepath)
        print(f"[VISUAL LOG] Saved raw state screenshot to: {raw_filepath}")
        
        # B. Send screenshot to Gemini to plan the next action
        prompt = f"""
        You are an autonomous QA testing agent. 
        Your overall goal is: "{goal}"
        
        Analyze the attached screenshot and plan the next single action to get closer to the goal.
        
        TIPS FOR EFFICIENCY:
        - If you need to type text into an input box, you can use the 'type' action directly and specify both the input coordinates and the 'text_to_type'. The system will automatically click to focus it and type the text in a single step.
        - If the input box is already focused or the search suggestion dropdown is open, do not click it again. Immediately use the 'type' action to type the text.
        
        CRITICAL COORDINATE INSTRUCTION:
        All coordinates returned in click_coords must be normalized to a 0 to 1000 scale, where:
        - [0, 0] is the top-left corner of the image.
        - [1000, 1000] is the bottom-right corner of the image.
        - [500, 500] is the exact center of the screen.
        For example, if the target is at X=50% and Y=40% of the image, return [500, 400].
        
        If the overall goal has been fully achieved (e.g. you are on the final target page or state and no further actions are needed), set action to 'done'.
        """
        
        # List of models to try in sequence to bypass temporary server load
        models_to_try = ['gemini-2.5-flash', 'gemini-3.5-flash', 'gemini-2.0-flash']
        response = None
        for model_name in models_to_try:
            print(f"[*] Planning next action using model: {model_name}...")
            
            # Retry mechanism for temporary server busy (503) or rate limits (429)
            retries = 3
            delay = 3
            for attempt in range(retries):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=[image, prompt],
                        config=dict(
                            response_mime_type="application/json",
                            response_schema=AgentAction,
                        )
                    )
                    print(f"[+] Success with {model_name}!")
                    break
                except Exception as e:
                    err_str = str(e)
                    if ("503" in err_str or "429" in err_str) and attempt < retries - 1:
                        print(f"[!] Server busy or rate limited ({err_str[:80]}...). Retrying in {delay}s (Attempt {attempt+1}/{retries})...")
                        await asyncio.sleep(delay)
                        delay *= 2  # Exponential backoff
                    else:
                        print(f"[!] Error calling model {model_name}: {e}")
                        break
            if response:
                break
            else:
                print("[*] Switching to next fallback model...")
                
        if not response:
            print("[!] Failed to get response from any model. Exiting loop.")
            break
            
        # C. Parse the structured JSON response
        try:
            action_data = json.loads(response.text)
        except Exception as e:
            print(f"[!] JSON Parsing error: {e}. Output was: {response.text}")
            break
            
        reason = action_data.get("reason", "")
        action = action_data.get("action", "").lower()
        target = action_data.get("target", "")
        coords = action_data.get("click_coords")
        text_to_type = action_data.get("text_to_type")
        
        # Translate normalized coordinates (0-1000) to viewport pixel coordinates (1024x768)
        x_pixel, y_pixel = None, None
        if coords:
            x_norm, y_norm = coords
            x_pixel = int((x_norm / 1000.0) * 1024)
            y_pixel = int((y_norm / 1000.0) * 768)
        
        print(f"\nAI Reason: {reason}")
        print(f"Decided Action: {action.upper()} on '{target}'")
        if coords:
            print(f"Normalized Coords: {coords} -> Translated Pixels: ({x_pixel}, {y_pixel})")
        if text_to_type:
            print(f"Text to Type: '{text_to_type}'")
            
        # Create a directory for annotated screenshots
        os.makedirs(run_dir, exist_ok=True)
        
        # Save a copy of the screenshot with the action annotated (if click or type)
        if (action == 'click' or action == 'type') and x_pixel is not None and y_pixel is not None:
            try:
                # Draw a red target dot at the translated pixel coordinates
                draw = ImageDraw.Draw(image)
                radius = 15
                draw.ellipse([x_pixel - radius, y_pixel - radius, x_pixel + radius, y_pixel + radius], outline="red", width=3)
                draw.line([x_pixel - 25, y_pixel, x_pixel + 25, y_pixel], fill="red", width=2)
                draw.line([x_pixel, y_pixel - 25, x_pixel, y_pixel + 25], fill="red", width=2)
                
                log_filepath = f"{run_dir}/step_{step}_{action}.png"
                image.save(log_filepath)
                print(f"[VISUAL LOG] Saved annotated action screenshot to: {log_filepath}")
            except Exception as draw_err:
                print(f"[!] Warning: Failed to draw or save annotated screenshot: {draw_err}")
        
        # D. Execute the planned action using Playwright
        if action == 'done':
            print("\n[SUCCESS] AI declared the goal is achieved! Exiting loop.")
            success = True
            break
            
        elif action == 'click' and x_pixel is not None and y_pixel is not None:
            print(f"[*] Executing Click at translated pixels ({x_pixel}, {y_pixel})...")
            await page.mouse.click(x_pixel, y_pixel)
            await page.wait_for_timeout(3000) # Wait for page reaction
            
        elif action == 'type' and text_to_type:
            # Focus on the element first if coordinates are provided
            if x_pixel is not None and y_pixel is not None:
                print(f"[*] Clicking to focus input box at ({x_pixel}, {y_pixel})...")
                await page.mouse.click(x_pixel, y_pixel)
                await page.wait_for_timeout(1000)
                
            print(f"[*] Typing: '{text_to_type}'...")
            await page.keyboard.type(text_to_type)
            await page.wait_for_timeout(500)
            
            # Press Enter to submit the search
            print("[*] Pressing Enter key to submit...")
            await page.keyboard.press("Enter")
            await page.wait_for_timeout(3000) # Wait for page loading
            
        elif action == 'wait':
            print("[*] Waiting for 3 seconds...")
            await page.wait_for_timeout(3000)
            
        else:
            print(f"[!] Unknown or malformed action: {action}")
            break
            
    # E. Final verification assertion
    if success:
        current_url = page.url
        # Verify if the Playwright Docs page loaded successfully
        if "playwright.dev" in current_url and "docs" in current_url:
            print("\n==================================================")
            print("[TEST PASSED] Verification successful!")
            print(f"Goal Met: Playwright Docs page loaded. Current URL: {current_url}")
            print("==================================================\n")
            return True
        else:
            print("\n==================================================")
            print("[TEST FAILED] AI claimed 'done', but page verification failed.")
            print(f"Expected Playwright docs page, but current URL is: {current_url}")
            print("==================================================\n")
            return False
    else:
        print("\n==================================================")
        print("[TEST FAILED] AI agent failed to achieve the test goal.")
        print(f"Reason: Loop ended without achieving 'done' state.")
        print("==================================================\n")
        return False

async def main():
    # Natural language testing goal
    TEST_GOAL = "Search for 'Playwright' on DuckDuckGo, click the official Playwright website link (playwright.dev) in the search results, and then click the 'Get Started' button on the Playwright website."
    
    async with async_playwright() as p:
        print("[*] Launching Chromium browser...")
        browser = await p.chromium.launch(headless=False) # Must be False so you can see the action!
        context = await browser.new_context(viewport={"width": 1024, "height": 768})
        page = await context.new_page()
        
        print("[*] Navigating to DuckDuckGo.com...")
        await page.goto("https://duckduckgo.com")
        await page.wait_for_timeout(3000) # Wait for page load
        
        # Generate run folder based on timestamp to prevent overwriting images
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_dir = f"logs/run_{run_id}"
        print(f"[*] Visual test artifacts will be saved in: {run_dir}")
        
        test_passed = await execute_agent_loop(page, TEST_GOAL, max_steps=8, run_dir=run_dir)
        if not test_passed:
            raise AssertionError("[FAIL] Test execution failed verification checks.")
        
        print("[*] Closing browser in 3 seconds...")
        await asyncio.sleep(3)
        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
