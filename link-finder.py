import time
import requests
from bs4 import BeautifulSoup
import google.generativeai as genai
import pandas as pd
import os

# --- CONFIGURATION ---
API_KEY = "YOUR_GEMINI_API_KEY"
MODEL_NAME = "gemini-2.5-flash" # Updated to the model you found works

INPUT_CSV = "Library URLs Internal Linking.csv"
OUTPUT_CSV = "final_internal_linking_audit.csv"
URL_COLUMN_NAME = "URL" 

# THE TARGET URL
TARGET_URL = "https://yourdomain.com/product-page-url" 

# --- SETUP ---
genai.configure(api_key=API_KEY)
model = genai.GenerativeModel(MODEL_NAME)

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
        
        # --- STEP 1: AGGRESSIVE CLEANING (Remove Noise) ---
        # Remove standard noise tags immediately
        for element in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript", "iframe"]):
            element.extract()
            
        # Remove elements by class name (common footer/sidebar labels)
        garbage_classes = ['sidebar', 'widget', 'menu', 'nav', 'footer', 'copyright', 'related', 'share', 'ad-container']
        for tag in soup.find_all(True, {"class": True}):
            # Check if any class matches our garbage list
            css_classes = tag.get("class")
            if css_classes and any(garbage in str(c).lower() for c in css_classes for garbage in garbage_classes):
                tag.extract()

        # --- STEP 2: ISOLATE MAIN CONTENT (The "Hunter" Logic) ---
        # Try to find the specific container where articles usually live
        main_content = None
        
        # Priority 1: Semantic HTML5 tags
        if soup.find('main'):
            main_content = soup.find('main')
        elif soup.find('article'):
            main_content = soup.find('article')
        # Priority 2: Common WordPress/CMS Content IDs
        elif soup.find(id='content'):
            main_content = soup.find(id='content')
        elif soup.find(class_='entry-content'):
            main_content = soup.find(class_='entry-content')
        else:
            # Fallback: Use the cleaned body (since we already stripped nav/footer above)
            main_content = soup.body

        if not main_content:
            return None # Page is empty or weird

        # --- STEP 3: CHECK FOR EXISTING LINKS (Strictly in Main Content) ---
        # Now we search for the link ONLY within 'main_content'
        existing_links = main_content.find_all('a', href=True)
        for link in existing_links:
            if target_url in link['href']:
                return "ALREADY_LINKED"

        # --- STEP 4: RETURN TEXT ---
        text = main_content.get_text(separator=' ')
        
        # Clean whitespace
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        text = '\n'.join(chunk for chunk in chunks if chunk)
        
        return text[:15000] 
        
    except Exception as e:
        # print(f"Error: {e}") 
        return None

def generate_target_profile(target_text):
    print("   ...Analyzing target page...")
    prompt = f"""
    Create a short "Link Building Profile" for this text.
    Format: PRODUCT_NAME, KEY_TOPICS, DESCRIPTION.
    TEXT: {target_text[:10000]}
    """
    response = model.generate_content(prompt)
    return response.text.strip()

def analyze_for_links(article_text, target_profile):
    prompt = f"""
    You are an SEO specialist.
    TARGET PROFILE: {target_profile}
    
    TASK: Scan the ARTICLE TEXT. Find sections HIGHLY relevant to the target product.
    CRITERIA:
    - Ignore sections that already mention the product.
    - Return "NO_OPPORTUNITY" if relevance is not High.
    
    Return 1-3 opportunities:
    Relevance: High | Context: "..." | Suggested Anchor: "..."
    
    ARTICLE TEXT:
    {article_text}
    """
    try:
        response = model.generate_content(prompt)
        return response.text.strip()
    except Exception:
        return "API_ERROR"

# --- MAIN EXECUTION ---
print(f"--- STARTING AUDIT ---")

# 1. Get Target Profile
# We use 'IGNORE_SELF' logic implicitly by just grabbing text
target_text_raw = get_main_content_and_check_links(TARGET_URL, "IGNORE_SELF")
if not target_text_raw:
    print("Error: Could not read Target URL.")
    exit()

target_profile = generate_target_profile(target_text_raw)
print(f"Target Profile: Loaded.\n")

# 2. Process URLs
df = pd.read_csv(INPUT_CSV)
urls = df[URL_COLUMN_NAME].tolist()
results = []

for i, url in enumerate(urls):
    print(f"[{i+1}/{len(urls)}] Checking: {url}", end="\r")
    
    # This now runs the NEW cleaner logic
    article_text = get_main_content_and_check_links(url, TARGET_URL)
    
    if article_text == "ALREADY_LINKED":
        # It skips silently (optional: print "Skipping - Linked in Body")
        continue 
        
    if article_text and len(article_text) > 300:
        analysis = analyze_for_links(article_text, target_profile)
        
        if "High" in analysis and "NO_OPPORTUNITY" not in analysis:
            print(f"\n   >>> MATCH FOUND! Saving {url}")
            results.append({"URL": url, "Analysis": analysis})
            pd.DataFrame(results).to_csv(OUTPUT_CSV, index=False)
            
    time.sleep(4) 

print(f"\nDone! Results saved to {OUTPUT_CSV}")
