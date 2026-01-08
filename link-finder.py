import time
import requests
from bs4 import BeautifulSoup
import google.generativeai as genai
import pandas as pd
import os

# --- CONFIGURATION ---
API_KEY = "YOUR_GEMINI_API_KEY"
MODEL_NAME = "gemini-2.5-flash" 

INPUT_CSV = "Library URLs Internal Linking.csv"
OUTPUT_CSV = "universal_linking_audit.csv"
URL_COLUMN_NAME = "URL" 

# THE TARGET URL
TARGET_URL = "https://yourdomain.com/target-page" 

# CHOOSE YOUR MODE: "PRODUCT", "BLOG", or "CASE_STUDY"
TARGET_TYPE = "PRODUCT"

# --- SETUP ---
genai.configure(api_key=API_KEY)
model = genai.GenerativeModel(MODEL_NAME)

def get_prompts(mode):
    """Returns the correct prompts based on the Target Type."""
    
    if mode == "PRODUCT":
        profile_prompt = """
        Analyze the text. Create a "Link Building Profile".
        Format: PRODUCT_NAME, CORE_PROBLEM_SOLVED, KEY_FEATURES.
        """
        analysis_instruction = """
        TASK: Find sections where the content discusses a PROBLEM that this product solves, or a FEATURE this product offers.
        GOAL: Drive commercial intent.
        Example Match: "It's hard to track data." -> Link "track data" to the Analytics Dashboard product.
        """
        
    elif mode == "BLOG":
        profile_prompt = """
        Analyze the text. Create a "Content Profile".
        Format: CORE_TOPIC, KEY_CONCEPTS_DEFINED, TARGET_AUDIENCE.
        """
        analysis_instruction = """
        TASK: Find sections where the CORE TOPIC is mentioned as a concept or noun, but not explained in depth.
        GOAL: Create "Learn More" / Hub-and-Spoke links.
        Example Match: "You need a strong SEO strategy." -> Link "SEO strategy" to the "How to build an SEO Strategy" guide.
        """
        
    elif mode == "CASE_STUDY":
        profile_prompt = """
        Analyze the text. Create a "Proof Profile".
        Format: CLIENT_INDUSTRY, MAIN_RESULT_ACHIEVED, STRATEGY_USED.
        """
        analysis_instruction = """
        TASK: Find generic claims or promises of success that need specific proof.
        GOAL: specific "Proof" / Validation links.
        Example Match: "This strategy increases revenue." -> Link "increases revenue" to the Case Study showing 300% growth.
        """
    
    return profile_prompt, analysis_instruction

def get_main_content_and_check_links(url, target_url):
    """
    1. Fetches page.
    2. ISOLATES the main content (removes nav/footer first).
    3. Checks if the link exists ONLY in that main content.
    4. Returns the clean text.
    """
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # --- CLEANING ---
        for element in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript", "iframe"]):
            element.extract()
            
        garbage_classes = ['sidebar', 'widget', 'menu', 'nav', 'footer', 'copyright', 'related', 'share', 'ad-container']
        for tag in soup.find_all(True, {"class": True}):
            css_classes = tag.get("class")
            if css_classes and any(garbage in str(c).lower() for c in css_classes for garbage in garbage_classes):
                tag.extract()

        # --- ISOLATE MAIN CONTENT ---
        main_content = None
        if soup.find('main'): main_content = soup.find('main')
        elif soup.find('article'): main_content = soup.find('article')
        elif soup.find(id='content'): main_content = soup.find(id='content')
        elif soup.find(class_='entry-content'): main_content = soup.find(class_='entry-content')
        else: main_content = soup.body

        if not main_content: return None

        # --- CHECK EXISTING LINKS ---
        existing_links = main_content.find_all('a', href=True)
        for link in existing_links:
            if target_url in link['href']:
                return "ALREADY_LINKED"

        # --- RETURN TEXT ---
        text = main_content.get_text(separator=' ')
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        text = '\n'.join(chunk for chunk in chunks if chunk)
        
        return text[:15000] 
        
    except Exception:
        return None

def generate_target_profile(target_text, prompt_instruction):
    print("   ...Profiling Target URL...")
    prompt = f"""
    {prompt_instruction}
    
    TEXT TO ANALYZE:
    {target_text[:10000]}
    """
    response = model.generate_content(prompt)
    return response.text.strip()

def analyze_for_links(article_text, target_profile, analysis_instruction):
    prompt = f"""
    You are an SEO Internal Linking Specialist.
    
    TARGET PROFILE:
    ---
    {target_profile}
    ---
    
    {analysis_instruction}
    
    CRITERIA:
    - Only report opportunities that are a "High" match.
    - If the relevance is Medium, Low, or unrelated, return "NO_OPPORTUNITY".
    - Do NOT suggest links if the text is already linking to something else.
    
    Return 1-3 opportunities in this format:
    Relevance: High | Context: "...sentence from article..." | Suggested Anchor: "anchor text"
    
    ARTICLE TEXT:
    {article_text}
    """
    try:
        response = model.generate_content(prompt)
        return response.text.strip()
    except Exception:
        return "API_ERROR"

# --- MAIN EXECUTION ---
print(f"--- STARTING AUDIT: MODE = {TARGET_TYPE} ---")

# 1. Get Prompts
prof_prompt, analyze_prompt = get_prompts(TARGET_TYPE)

# 2. Profile the Target
target_text_raw = get_main_content_and_check_links(TARGET_URL, "IGNORE_SELF")
if not target_text_raw:
    print("Error: Could not read Target URL.")
    exit()

target_profile = generate_target_profile(target_text_raw, prof_prompt)
print(f"Target Profile: Loaded.\n")

# 3. Analyze List
df = pd.read_csv(INPUT_CSV)
urls = df[URL_COLUMN_NAME].tolist()
results = []

for i, url in enumerate(urls):
    print(f"[{i+1}/{len(urls)}] Checking: {url}", end="\r")
    
    article_text = get_main_content_and_check_links(url, TARGET_URL)
    
    if article_text == "ALREADY_LINKED":
        continue 
        
    if article_text and len(article_text) > 300:
        # Pass the dynamic prompt instruction here
        analysis = analyze_for_links(article_text, target_profile, analyze_prompt)
        
        if "High" in analysis and "NO_OPPORTUNITY" not in analysis:
            print(f"\n   >>> MATCH FOUND! Saving {url}")
            results.append({"URL": url, "Analysis": analysis})
            pd.DataFrame(results).to_csv(OUTPUT_CSV, index=False)
            
    time.sleep(4) 

print(f"\nDone! Results saved to {OUTPUT_CSV}")
