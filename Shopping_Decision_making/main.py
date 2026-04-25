
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from urllib.parse import urlparse

import requests

from bs4 import BeautifulSoup
import re

# Decision engine
def assess_risk(rating: float|None, review_count:int| None) -> dict:
    if review_count is None or rating is None:
        return{
            "verdict": "RISKY",
            "reason": "Missing rating or review data",
            "action": "Wait for more reviews or look for alternatives"
        }

    if review_count ==0:
        return{
            "verdict": "RISKY",
            "reason": "No reviews available",
            "action": "Wait for more reviews or look for alternatives"
        }
    
    if review_count < 20:
        return{
            "verdict": "RISKY",
            "reason": "very few reviews to trust the rating",
            "action": "Wait for more reviews or look for alternatives"
        }

    if rating >= 4.5 and review_count < 50:
        return{
            "verdict": "RISKY",
            "reason": "High rating with low review",
            "action": "Wait for more reviews or look for alternatives"
        }

    return{
        "verdict": "SAFE",
        "reason": "Sufficient reviews with a reasonable rating",
        "action": "Product appears safe to consider"
    }


# parse rating and review count
def extract_rating_and_reviews(html: str) -> tuple[float |None, int |None]:
    # Converts raw HTML into a searchable tree
    soup = BeautifulSoup(html, "html.parser")

    rating= None
    review_count= None

    
    # Search the HTML tree for rating tag
    rating_tag = soup.find("span",{"data-hook":"rating-out-of-text"})
    # fallback class matching
    if not rating_tag:
        rating_tag= soup.find("span",class_=re.compile("a-icon-alt"))

    if rating_tag:
        text = rating_tag.get_text(strip=True)
        match = re.search(r"([0-9.]+)", text)
        if match:
            rating = float(match.group(1))

    # Search the HTML tree for review tag
    review_tag = soup.find("span", id="acrCustomerReviewText")

    if review_tag:
        text = review_tag.get_text(strip=True)
        match = re.search(r"([\d,]+)", text)
        if match:
            review_count = int(match.group(1).replace(",", ""))

    return rating, review_count

# define a function that take a URl and retrun HTML text or NOne
def fetch_product_page(url:str) ->str|None:
    # Amazon blocks requests that do not come from a browser, that why we need to add headers
    headers ={
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko)" 
        "Chrome/58.0.3029.110 Safari/537.3"),

        "Accept-Language": "en-US, en; q=0.9"
    }

    # Everything involving the internet can fail, that's why we use try except
    try:
        response = requests.get(url, headers= headers, timeout=10)
        # HTTP status code = 200 means success
        if response.status_code != 200:
            return None

        return response.text
    except requests.RequestException:
        return None

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # allow all for development
    allow_credentials=True,
    allow_methods=["*"],  # allows OPTIONS, POST, etc.
    allow_headers=["*"],
)

class ProductRequest(BaseModel):
    url: str

def extract_asin(url: str) ->str| None:
    parsed = urlparse(url)
    parts = parsed.path.split("/")
    for i in range(len(parts)):
        if parts[i] == "dp" and i+1 < len(parts):
            asin= parts[i+1]
        elif parts[i] == "product" and i+1 < len(parts):
            asin= parts[i+1]
        else:
            continue

        if asin.isalnum() and len(asin) == 10:
            return asin

    return None

@app.post("/analyze")
def analyze_product(data: ProductRequest):
    expanded_url = expand_amazon_short_url(data.url)
    if not is_valid_url(expanded_url):
        raise HTTPException(
            status_code= 400,
            detail="Invalid Amazon product URL"
        )
    asin = extract_asin(expanded_url)

    if not asin:
        raise HTTPException(
            status_code= 400,
            detail="Could not extract ASIN"
        )
    
    html = fetch_product_page(data.url)
    if not html:
        return{
            "status": "ERROR",
            "message": "Unable to access product at the moment"
        }

    rating, review_count = extract_rating_and_reviews(html)

    decision = assess_risk(rating, review_count)
    
    return{
        "url": expanded_url,
        "asin": asin,
        "rating": rating,
        "review_count": review_count,
        "decision": decision
        }
    
def expand_amazon_short_url(url: str) -> str:
    try:
        response = requests.get(
            url,
            allow_redirects=True,
            timeout=10,
            headers ={
                "User-agent": "Mozilla/5.0"
            }
        )
        return response.url
    except requests.RequestException:
        return url

def is_valid_url(url: str) ->bool:
    parsed = urlparse(url)

    if "amazon." not in parsed.netloc:
        return False
    if "/dp/" in parsed.path or "/gp/product/" in parsed.path:
        return True

    return False

