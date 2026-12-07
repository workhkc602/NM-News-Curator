import os
import logging
import httpx
import feedparser
import re
import json  
import time
import ssl
import markdown2  # Make sure to run 'pip install markdown2'
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta, timezone 
from bs4 import BeautifulSoup
from urllib.parse import urljoin

# Set up logging
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. Configuration & Global Keywords
# ---------------------------------------------------------------------------
def get_env(name: str, default: str = None):
    value = os.environ.get(name)
    if value is None:
        if default is not None: return default
        raise KeyError(f"Missing environment variable: {name}")
    return value

# Global Keywords - Moved here so all functions can see them
BIZ_MARKERS = [
    "Tender", "招標", "招标", "Contract", "合約", "合约", "Consultancy", "顧問", "顾问",
    "EOI", "Forecast", "Expression of Interest", "Technical and Fee Proposal", 
    "Land Sale", "賣地", "卖地", "Awarded", "Successful Tenderer", "中標者", "中标者",
    "批出", "Premium", "地價", "地价", "Acquisition", "Successful Bidder",
    "Disposal", "土地處置", "土地处置", "Acquired", "收購", "收购", "Lot No.", "地段編號", "地段编号",
    "片區開發", "片区开发", "Fitting-out", "Fit-out", "Renovation", 
    "翻新", "Tenancy", "租賃", "租赁", "License", "牌照", "Design and Build", "D&B", 
    "Alteration", "Addition", "A&A", "Maintenance", "Repair",
    "Large-scale land disposal", "大口徑土地供應", "大口径土地供应",
    "Strategic Enterprise", "重點企業", "重点企业", "Funding approval", "撥款", "拨款", "財委會", "财委会",
    "Pilot area", "試點", "试点", "先行先試", "先行先试", "Anchor enterprises", "龍頭企業", "龙头企业",
    "Public-private partnership", "PPP", "公私營合作", "公私营合作",
    "Data Park", "數據園區", "数据园区", "Data Centre Hub", "數據中心集群", "数据中心集群",
    "New Industrialization", "新型工業化", "新型工业化", "Financing", "融資", "融资",
    "Task Force", "專責小組", "专责小组", "Advisory Committee", "諮詢委員會", "咨询委员会",
    "HKPC", "Productivity Council", "生產力局", "生产力局", "Inspection", "考察"
]

NM_MARKERS = [
    "Northern Metropolis", "北部都會區", "北部都会区", "北都", "Four Zones", "NM Highway", "Metropolis Highway",
    "San Tin Technopole", "新田科技城", "Innovation and Technology Zone", "I&T Zone",
    "High-end Professional Services", "Logistics Hub", "Boundary Commerce",
    "Blue and Green Recreation", "University Town", "大學城", "大学城", "UniTown",
    "Kwu Tung", "古洞", "Fanling North", "粉嶺北", "粉岭北", "Fanling Bypass", "粉嶺繞道", "粉岭绕道",
    "Northern Link", "北環綫", "北环线", "Hung Shui Kiu", "洪水橋", "洪水桥", "HSK",
    "Ha Tsuen", "廈村", "厦村", "Yuen Long South", "元朗南", "Lok Ma Chau", "落馬洲", "落马洲", "Hetao", "河套",
    "HSITP", "Ngau Tam Mei", "牛潭尾", "Ma Tso Lung", "馬草壟", "马草垄", "Sandy Ridge", "沙嶺", "沙岭",
    "Lau Fau Shan", "流浮山", "New Territories North", "新界北",
    "NOL", "Central Rail Link", "中鐵綫", "中铁线", "Western Railway",
    "NMUT", "北都大學城", "北都大学城", "Working Group on University Town",
    "Hong Kong-Shenzhen I&T Park", "港深創科園", "港深创科园", "Loop",
    "Dedicated legislation", "專屬法例", "专属法例", "北都條例", "北都条例",
    "Industry-driven", "產業帶動", "产业带动", "產業導向", "产业导向", "Hetao Hong Kong Park", "河套香港園區", "河套香港园区",
    "Sejong", "世宗市", "Korea visit", "15th Five-Year Plan", "十五五",
    "I&T ecosystem", "創科生態圈", "创科生态圈","Sandy Ridge Data Park", "沙嶺數據園區", "沙岭数据园区",
    "Financial Advisory Working Group", "金融諮詢工作小組", "金融咨询工作小组",
    "OASES", "引進重點企業辦公室", "引进重点企业办公室",
    "Innovation and Technology Commission", "創新科技署", "创新科技署",
    "YL/20", "ND/20", "CE 16/20", "CE 8/20", "CE 9/20", "CE 14/20", "SS R50"
]

LLM_API_KEY = get_env("LLM_API_KEY")
LLM_BASE_URL = get_env("LLM_BASE_URL", "https://openrouter.ai/api/v1")
LLM_MODEL = get_env("LLM_MODEL", "deepseek/deepseek-v4-pro")

SMTP_HOST = get_env("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(get_env("SMTP_PORT", "587"))
SMTP_USER = get_env("SMTP_USER")
SMTP_PASS = get_env("SMTP_PASS")
EMAIL_TO = get_env("EMAIL_TO")
SENDER_EMAIL = get_env("SENDER_EMAIL")
SENDER_NAME = get_env("SENDER_NAME", "NM News Curator")
HOURS_LOOKBACK = int(get_env("HOURS_LOOKBACK", "160"))

# ---------------------------------------------------------------------------
# 2. Helpers
# ---------------------------------------------------------------------------
def is_expired(text):
    date_patterns = [
        r'(\d{1,2})[\/\-\. ](\d{1,2})[\/\-\. ](\d{4})',
        r'(\d{4})[\/\-\. ](\d{1,2})[\/\-\. ](\d{1,2})',
        r'(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4})'
    ]
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for pattern in date_patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        for match in matches:
            try:
                if len(match[1]) > 2: 
                    dt = datetime.strptime(f"{match[0]} {match[1]} {match[2]}", "%d %b %Y")
                elif len(match[0]) == 4: 
                    dt = datetime.strptime(f"{match[0]}-{match[1]}-{match[2]}", "%Y-%m-%d")
                else: 
                    dt = datetime.strptime(f"{match[0]}-{match[1]}-{match[2]}", "%d-%m-%Y")
                if dt < today: return True
            except: continue
    return False

# ---------------------------------------------------------------------------
# 3. Scraping Functions
# ---------------------------------------------------------------------------
def fetch_rss(url, source_name, source_type, timeout=20.0):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Referer": "https://www.google.com/"
    }
    entries = []
    now = datetime.now(timezone.utc)
    threshold = now - timedelta(hours=HOURS_LOOKBACK)
    try:
        with httpx.Client(headers=headers, follow_redirects=True, timeout=timeout) as client:
            response = client.get(url)
            feed = feedparser.parse(response.content)
            for e in feed.entries:
                published_time = None
                if hasattr(e, 'published_parsed') and e.published_parsed:
                    published_time = datetime.fromtimestamp(time.mktime(e.published_parsed), timezone.utc)
                if published_time and published_time < threshold:
                    continue 
                entries.append({
                    "title": e.get("title", ""), 
                    "body": e.get("summary", ""), 
                    "link": e.get("link", ""), 
                    "source_type": source_type, 
                    "source_name": source_name
                })
        return entries
    except Exception as ex:
        log.error(f"Error fetching {source_name}: {ex}")
        return []
def fetch_web_headlines(url, source_name, source_type):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Referer": "https://www.google.com/"
    }
    entries = []
    
    try:
        # We open the client once
        with httpx.Client(headers=headers, follow_redirects=True, timeout=25.0, verify=False) as client:
            
            # --- START OF RETRY LOGIC ---
            response = None
            for attempt in range(3): # Try up to 3 times
                try:
                    response = client.get(url)
                    if response.status_code == 200:
                        break # Success! Break out of the retry loop
                    
                    log.warning(f"Attempt {attempt + 1} for {source_name} returned status {response.status_code}")
                except Exception as e:
                    log.warning(f"Attempt {attempt + 1} for {source_name} failed: {e}")
                
                if attempt < 2: # Don't sleep after the last attempt
                    time.sleep(2) 
            
            # If after 3 tries we still don't have a 200, we exit
            if not response or response.status_code != 200:
                log.error(f"Failed to fetch {source_name} after 3 attempts.")
                return []
            # --- END OF RETRY LOGIC ---

            # 1. Detect if the content is XML or HTML
            content_type = response.headers.get('Content-Type', '').lower()
            # We check the URL extension, the Header, and the actual start of the file
            is_xml = (
                url.endswith('.xml') or 
                'xml' in content_type or 
                response.content.strip().startswith(b'<?xml')
            )

            # 2. Assign the correct parser
            if is_xml:
                # Uses the XML parser for RSS/Bridge links to stop the warning
                soup = BeautifulSoup(response.content, 'xml')
                for item in soup.find_all(['item', 'entry']):
                    title_tag = item.find('title')
                    link_tag = item.find('link')
                    
                    # Handle different XML link formats
                    href = ""
                    if link_tag:
                        href = link_tag.get('href') if link_tag.get('href') else link_tag.text
                    
                    if title_tag and href:
                        entries.append({
                            "title": title_tag.get_text(strip=True),
                            "body": "",
                            "link": urljoin(url, href.strip()),
                            "source_type": source_type,
                            "source_name": source_name
                        })
            else:
                # Uses the HTML parser for standard news sites
                soup = BeautifulSoup(response.content, 'lxml')
            
                for link in soup.select('a[href*="/news/"], a[href*="/article/"]'):
                    title = link.get_text(strip=True)
                    raw_href = link.get('href')
                
                    if len(title) > 10 and raw_href:
                        full_url = urljoin(url, raw_href.strip())
                    
                        entries.append({
                            "title": title,
                            "body": "",
                            "link": full_url,
                            "source_type": source_type,
                            "source_name": source_name
                        })
        
        return entries[:15]
        
    except Exception as ex:
        log.error(f"Manual Scrape Error for {source_name}: {ex}")
        return []
        
def fetch_html_tenders(url, source_name):
    # --- 1. SET UP LEGACY SSL BYPASS ---
    ctx = ssl.create_default_context()
    # This flag (0x4) allows connection to older university servers (EdUHK fix)
    ctx.options |= 0x4  
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE 

    # --- 2. UPDATED HEADERS ---
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Referer": "https://www.google.com/"
    }
    
    entries = []
    try:
        # --- 3. USE verify=ctx AND SLIGHTLY LONGER TIMEOUT ---
        with httpx.Client(headers=headers, follow_redirects=True, timeout=25.0, verify=ctx) as client:
            response = client.get(url)
            response.raise_for_status() 
            
            soup = BeautifulSoup(response.text, 'lxml')
            for tag in soup.find_all('a', href=True):
                text = tag.get_text().strip()
                raw_href = tag['href'].strip()
                
                # Keep your original filtering logic exactly as it was
                if any(k.lower() in text.lower() for k in BIZ_MARKERS) and len(text) > 10:
                    if any(m.lower() in text.lower() for m in NM_MARKERS):
                        if is_expired(text): 
                            continue
                        full_url = urljoin(url, raw_href)
                        entries.append({
                            "title": text, 
                            "link": full_url, 
                            "source_type": "tender", 
                            "source_name": source_name
                        })
        return entries

    except httpx.HTTPStatusError as e:
        log.warning(f"⚠️ Site unavailable ({e.response.status_code}) for {source_name}. Skipping...")
        return []
    except httpx.ConnectTimeout:
        log.warning(f"⏱️ Connection timed out for {source_name}. Skipping...")
        return []
    except Exception as ex:
        log.error(f"❌ Unexpected Scrape Error for {source_name}: {ex}")
        return []

# ---------------------------------------------------------------------------
# 4. AI & Email Logic
# ---------------------------------------------------------------------------
def summarize(entries):
    clean_entries = []
    for item in entries:
        if isinstance(item, list):
            clean_entries.extend([i for i in item if isinstance(i, dict)])
        elif isinstance(item, dict):
            clean_entries.append(item)
    
    if not clean_entries:
        return "No valid data found to summarize."

    articles_text = ""
    for i, e in enumerate(clean_entries):
        articles_text += f"ENTRY #{i+1}\n"
        articles_text += f"SOURCE: {e.get('source_name', 'Unknown')}\n"
        articles_text += f"TYPE: {e.get('source_type', 'news')}\n"
        articles_text += f"TITLE: {e.get('title', 'No Title')}\n"
        articles_text += f"URL: {e.get('link', '')}\n\n"

    prompt = f"""You are a senior Business Development Manager for a QS firm. Your task is to curate a highly professional Opportunity Pipeline Report for Senior Partners.
    
    Start with the following:
    To: Senior Partners / Board of Directors
    From: NM News Curator
    Date: {datetime.now().strftime('%B %d, %Y')}
    Subject: Northern Metropolis (NM) & Major Projects: Opportunity Pipeline Report

    ### Executive Strategic Summary
    Synthesize a 3-bullet point summary of the most significant strategic movements from the provided articles. 
    CRITICAL: Do NOT repeat the text of these instructions. Do NOT say "I was told to pay attention to data centers." Instead, report on the actual data center news found. If significant data center activity is present, highlight the M&E fit-out implications naturally.
    (Add an extra empty line before this summary).

    CATEGORIES TO ORGANIZE BY:
    1. "### Upcoming Tenders & Consultancy Notices"
    2. "### HKSAR Gov Press Releases"
    3. "### NM Strategic Policy & Market Context" (Includes Land Sale Results, Successful Tenderers, Committees, Task Forces, and Developer movements).
    
    QUALIFICATION RULES (DO NOT INCLUDE AN ENTRY IF):
    1. It is an event that has already occurred (e.g., "Bypass now open").
    2. It is pure tourism/general interest (e.g., "Golden Week traffic").
    3. The link is a generic 404.
    
    QUALIFICATION & DISCARD RULES:
    1. GEOGRAPHY IS PRIORITY: If an entry mentions a specific Northern Metropolis zone (e.g., Kwu Tung, Hung Shui Kiu, San Tin, Fanling North), INCLUDE IT even if it is a private developer update or market sentiment news.
    2. PRIVATE SECTOR RELEVANCE: News about major developers (e.g., Wheelock, SHKP, Henderson) launching projects in NM zones is STRATEGIC context for our partners. Do NOT discard these as "market trends."
    3. Discard: Only discard 404s, past events (e.g., "The bypass opened yesterday"), or news entirely unrelated to HK construction/land (e.g., "6m tourists for Golden Week").Discard any tender notice or forecast whose expression-of-interest deadline, or tentative tender-out window has already passed relative to today's date.
    4. LAND SALE RESULTS: Successful land tender awards (who bought the land and for how much) are high-priority strategic intelligence. Always include these in Category 3. They represent the "start" of a private sector project pipeline for our firm.

    OUTPUT STRUCTURE FOR CATEGORY 1:
    * **Title:** [English Title] | [Traditional Chinese Title]
      **Summary:** [2-3 sentences.]
      **Sector:** [Chosen Strategic Sector]
      **Opportunity Analysis:** [2-sentence unique QS value proposition. ONLY IF SPECIFIC/TECHNICAL. OTHERWISE OMIT.]
      [View Source Detail >](URL)

    STRATEGIC DIRECTIVE FOR CATEGORY 1:
    1. Analyze entries through a QS lens. Prioritize the Data Centre Hub developments, focusing on high-spec M&E fit-out opportunities and complex life-cycle costing.
    2. **CONDITIONAL ANALYSIS:** Only include "Opportunity Analysis" if you can provide a SHARP, technical QS insight (e.g., M&E fit-out, 招標前成本規劃, or land resumption). IF the insight is generic business filler, OMIT the "Opportunity Analysis" line entirely.

    STRATEGIC FOCUS SECTORS:
    - Transport and Infrastructure
    - Residential / Public Housing
    - Commercial / Corporate Fitouts
    - Retail / Hospitality
    - Healthcare / Education
    - Industrial / Data Centre
    - Maintenance / Energy
    
    OUTPUT STRUCTURE FOR CATEGORIES 2 & 3:
    * **Title:** [English Title] | [Traditional Chinese Title]
      **Summary:** [2-3 sentences to summarise the content only. DO NOT ADD ANY COMMENTS OR ANALYSIS.]
      **Sector:** [Chosen Strategic Sector]
      [View Source Detail >](URL)

    STRATEGIC DIRECTIVE FOR CATEGORY 3 (Market Context):
    1. LAND SALE ANALYSIS: When reporting on a successful land tender award, the summary MUST explicitly state:
    - The Successful Tenderer (Company Name).
    - The Winning Bid/Premium (e.g., $581M).
    - The Intended Use/GFA (e.g., High-Tier Data Centre, 116,365m2).

    STRICT FORMATTING RULES:
    1. ONE BULLET PER ENTRY: Only the "Title" line starts with a bullet (*). All subsequent lines (Summary, Sector, Analysis) must be indented or plain text, NOT bulleted.
    2. BILINGUAL HEADERS: All titles MUST be bilingual.
    3. SPACING: Add one empty line between each full entry.
    4. TERMINOLOGY: "The Loop" -> "落馬洲河套地區"; "Northern Metropolis" -> "北部都會區".

    ### Discarded Entries for Audit
    List every article NOT included above.
    - Title: [Title] | Reason: [1-sentence reason]
    
    Articles:
    {articles_text}"""

    max_retries = 3
    for attempt in range(max_retries):
        try:
            url = f"{LLM_BASE_URL}/chat/completions"
            log.info(f"AI Attempt {attempt + 1}. Routing via: {LLM_MODEL}")
            
            resp = httpx.post(
                url,
                headers={
                    "Authorization": f"Bearer {LLM_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": LLM_MODEL,
                    "messages": [{"role": "system", "content": "You are a resourceful formatting and translation engine. You follow the 'OUTPUT TEMPLATE' and 'STRATEGIC DIRECTIVE' exactly. You never use boilerplate business jargon. If you cannot provide a unique technical QS insight, you skip the Opportunity Analysis line entirely. All titles MUST be bilingual and start with '* **'."},
                                 {"role": "user", "content": prompt}],
                    "temperature": 0.1
                }, 
                timeout=300
            )
            
            if resp.status_code != 200:
                log.error(f"AI Error {resp.status_code}: {resp.text}")
                if attempt < max_retries - 1:
                    sleep_time = 20 * (2 ** attempt)  # 20s for attempt 1, 40s for attempt 2
                    log.info(f"Rate limited or busy. Waiting {sleep_time} seconds before retry...")
                    time.sleep(sleep_time)
                    continue
                return f"Summarization Error: {resp.status_code}"

            data = resp.json()
            return data['choices'][0]['message']['content'].strip()

        except Exception as e:
            log.error(f"AI Attempt {attempt + 1} failed: {e}")
            if attempt < max_retries - 1:
                time.sleep(15)
                continue
            return f"System Error: {e}"

def send_email(content):
    if not content or "Error" in str(content):
        log.error("Invalid content. Skipping email.")
        return
    
    try:
        msg = MIMEMultipart()
        msg['From'] = f"{SENDER_NAME} <{SENDER_EMAIL}>"
        msg['To'] = EMAIL_TO
        msg['Subject'] = f"NM News Digest — {datetime.now().strftime('%Y-%m-%d')}"

        # --- THE MAGIC SECTION: Convert Markdown to HTML ---
        # We use 'extras' to ensure links and line breaks look right
        html_body = markdown2.markdown(str(content), extras=["break-on-newline", "links"])

        # Add some CSS styling to make it look premium for the Board
        full_html = f"""
        <html>
          <head>
            <style>
              body {{ font-family: 'Segoe UI', Arial, sans-serif; line-height: 1.6; color: #333; }}
              h3 {{ color: #004a99; border-bottom: 2px solid #004a99; padding-bottom: 5px; margin-top: 25px; }}
              b {{ color: #000; }}
              ul {{ padding-left: 20px; }}
              li {{ margin-bottom: 12px; }}
              a {{ color: #0066cc; text-decoration: none; font-weight: bold; }}
              .footer {{ font-size: 12px; color: #777; margin-top: 30px; border-top: 1px solid #eee; padding-top: 10px; }}
            </style>
          </head>
          <body>
            {html_body}
            <div class="footer">
              This report was generated by the NM News Curator AI and curated manually. Confidential for Senior Partners / Board of Directors.
            </div>
          </body>
        </html>
        """
        
        # Change 'plain' to 'html' here
        msg.attach(MIMEText(full_html, 'html'))
        
        # --- SMTP SENDING ---
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
            log.info("Email sent successfully in HTML format!")
            
    except Exception as e:
        log.error(f"SMTP Error: {e}")

def is_fresh(url, days=7):
    """Returns True if the URL date is within the last X days."""
    # Pattern to find YYYYMM/DD in GIA URLs
    match = re.search(r'/(\d{6})/(\d{2})/', url)
    if match:
        date_str = match.group(1) + match.group(2) # e.g., '20251229'
        try:
            link_date = datetime.strptime(date_str, '%Y%m%d')
            cutoff = datetime.now() - timedelta(days=days)
            return link_date >= cutoff
        except ValueError:
            return True # If date parsing fails, keep it just in case
    return True # Keep non-GIA links or links without date patterns

# ---------------------------------------------------------------------------
# 5. Main Execution
# ---------------------------------------------------------------------------
def main():
    try:
        log.info("Starting NM-Omni Scraper...")
        all_entries = []
        
        tender_targets = [
            # --- PUBLIC SECTOR ---
            ("NM Portal", "https://www.nm.gov.hk/en/tender-contracts"),
            ("HKHA Business", "https://www.housingauthority.gov.hk/en/business-partnerships/tenders/index.html"),
            ("ArchSD Forecast", "https://www.archsd.gov.hk/en/newforecastconsultancies.html"),
            ("ArchSD EOI", "https://www.archsd.gov.hk/en/tenders-notices/consultancies/notices-of-invitation-for-expression-of-interest.html"),
            ("ArchSD Tech Proposals", "https://www.archsd.gov.hk/en/tenders-notices/consultancies/notices-of-invitation-for-technical-and-fee-proposal.html"),
            ("MTRC New Projects", "https://www.mtr.com.hk/en/corporate/tenders/new_projects.html"),
            ("MTRC Operating", "https://www.mtr.com.hk/en/corporate/tenders/or.html"),
            ("MTRC Property", "https://www.mtr.com.hk/en/corporate/tenders/property_services.html"),
            ("LandsD Tender Results", "https://www.landsd.gov.hk/en/resources/tender-result.html"),
            ("LandsD Press", "https://www.landsd.gov.hk/en/whats-new/news.html"),
            ("GIA Land Sale News", "https://www.info.gov.hk/gia/general/today.htm"),

            # --- INSTITUTIONS ---
            ("HSITP Loop", "https://www.hsitp.org/en/tender-notices"),
            ("EdUHK Tenders", "https://www.eduhk.hk/tender_notice/"),
            ("HSUHK Tenders", "https://fo.hsu.edu.hk/supplier/tender-notice/"),
            ("HKBU Tenders", "https://fohome.hkbu.edu.hk/for-suppliers/information/tender-notice.html"),
            ("PolyU Tenders", "https://tendering.polyu.edu.hk/Guest/en/index.htm"),
            ("CityU Tenders", "https://etender.cityu.edu.hk/Guest/en/GeneralInfo.aspx"),
            ("HKUST Tenders", "https://puro.hkust.edu.hk/etendering"),
            ("HKU Tenders", "https://www.feo.hku.hk/finance/suppliers/tendernotice.html")
        ]

        # 1. Scrape Tenders
        for name, url in tender_targets:
            all_entries.extend(fetch_html_tenders(url, name))

        # 2. Start News Scrape
        sources_path = os.path.join(os.path.dirname(__file__), 'sources.json')
        
        if os.path.exists(sources_path):
            with open(sources_path, 'r', encoding='utf-8') as f:
                rss_sources = json.load(f)
                
                # Define your anchors
                primary_anchors = ["SCMP - Hong Kong News", "HK01 - Community News"]
                
                for s in rss_sources:
                    # 1. THE LOGIC SWITCH (Updated to include The Standard)
                    if any(site in s['name'] for site in ["Wen Wei Po", "Ta Kung Pao", "The Standard", "am730"]):
                        log.info(f"Using Manual Scraper for: {s['name']}")
                        fetched_news = fetch_web_headlines(s['url'], s['name'], s['category'])
                    else:
                        current_timeout = 30.0 if s['name'] in primary_anchors else 15.0
                        if s['name'] in primary_anchors:
                            log.info(f"Checking primary anchor: {s['name']} (Extended Timeout)")
                        
                        fetched_news = fetch_rss(s['url'], s['name'], s['category'], timeout=current_timeout)
                    
                    # 2. LABEL AND STORE (Keep this part!)
                    for item in fetched_news:
                        item['source_type'] = 'news'
                        all_entries.append(item)
        
        # 3. Processing
        def flatten(items):
            flat = []
            for i in items:
                if isinstance(i, list): flat.extend(flatten(i))
                elif isinstance(i, dict): flat.append(i)
            return flat

        clean_list = flatten(all_entries)
        log.info(f"Total entries scraped: {len(clean_list)}")
        
        filtered = []
        for e in clean_list:
            link_to_check = e.get('link', '') 
            if not is_fresh(link_to_check, days=7): 
                continue
                
            title = str(e.get('title', ''))
            body = str(e.get('body', e.get('summary', '')))
            search_text = f"{title} {body}".lower()
            
            is_nm_relevant = any(m.lower() in search_text for m in NM_MARKERS)
            if is_nm_relevant:
                filtered.append(e)

        log.info(f"Entries matching NM markers: {len(filtered)}")

       # 4. Weekly Consolidation Logic
        base_path = os.path.dirname(os.path.abspath(__file__))
        CACHE_FILE = os.path.join(base_path, "weekly_opportunity_cache.json")
        
        # Ensure we are using Hong Kong Time for the day check
        hkt = timezone(timedelta(hours=8))
        now_hkt = datetime.now(hkt)
        today = now_hkt.weekday()  # 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri
        day_name = now_hkt.strftime('%A')
        
        log.info(f"Execution Day (HKT): {day_name} (Weekday index: {today})")

        # --- MONDAY & WEDNESDAY: STASH ONLY ---
        if today in [0, 2, 3]:
            existing_cache = []
            if os.path.exists(CACHE_FILE):
                try:
                    with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                        existing_cache = json.load(f)
                except Exception: 
                    existing_cache = []
            
            seen_titles = {item.get('title') for item in existing_cache}
            new_items_count = 0
            for item in filtered:
                if item.get('title') not in seen_titles:
                    existing_cache.append(item)
                    new_items_count += 1
            
            with open(CACHE_FILE, 'w', encoding='utf-8') as f:
                json.dump(existing_cache, f, ensure_ascii=False, indent=4)
            
            log.info(f"Stashed {new_items_count} new items. Cache now has {len(existing_cache)} items.")
            log.info(f"SUCCESS: Data saved for {day_name}. Exiting to prevent email.")
            return # <--- THIS IS THE STOP SIGN. IT PREVENTS THE REST OF MAIN()

        # --- FRIDAY: CONSOLIDATE & CONTINUE TO EMAIL ---
        elif today == 4:
            if os.path.exists(CACHE_FILE):
                try:
                    with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                        stashed_items = json.load(f)
                    
                    seen_titles = {item.get('title') for item in filtered}
                    for item in stashed_items:
                        if item.get('title') not in seen_titles:
                            filtered.append(item)
                    
                    log.info(f"Friday Consolidation: Added {len(stashed_items)} items from cache.")
                except Exception as e:
                    log.error(f"Error loading cache: {e}")
            else:
                log.info("Friday run: No cache file found, processing today's news only.")

        # --- TUESDAY/THURSDAY/WEEKEND: OPTIONAL ---
        else:
            log.info(f"Manual/Mid-week run on {day_name}. Proceeding to email without caching.")

        # --- Original Sorting and Emailing Logic (Now inside the Friday flow) ---
        if filtered:
            # Maintain your priority sorting for Government Portals
            govt_portals = [t[0] for t in tender_targets]
            filtered.sort(key=lambda x: 0 if x.get('source_name') in govt_portals else 1)
            
            # Increased limit slightly to 40 to account for a full week of news
            final_selection = filtered[:40] 
            log.info(f"Sending {len(final_selection)} items to AI.")
            
            digest = summarize(final_selection)
            if digest and "Error" not in str(digest):
                send_email(digest)
                if os.path.exists(CACHE_FILE):
                    os.remove(CACHE_FILE) 
                    log.info("Weekly cache successfully cleared after email confirmation.")
                log.info("Process complete: Weekly Friday email sent.")
            else:
                log.warning("AI Summary returned nothing or an error.")
        else:
            log.warning("Workflow finished: 0 items matched NM markers this week.")

    except Exception as e:
        log.error(f"CRITICAL SCRIPT ERROR: {str(e)}", exc_info=True)

if __name__ == "__main__":
    main()
