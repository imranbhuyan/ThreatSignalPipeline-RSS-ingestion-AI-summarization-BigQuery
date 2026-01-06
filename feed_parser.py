import hashlib
import ssl
import urllib.request
import requests
from datetime import datetime, timezone, timedelta
from gcs_utils import read_csv_from_gcs
import feedparser
from utils import normalize_url 
from dateutil.parser import parse as date_parse

# Create SSL context that allows unverified certificates for problematic feeds
ssl_context = ssl.create_default_context()
ssl_context.check_hostname = False
ssl_context.verify_mode = ssl.CERT_NONE

def generate_id(link, published_at):
    """Generates a consistent, unique ID for a news entry using a normalized URL."""
    normalized_link = normalize_url(link)
    raw = f"{normalized_link}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def parse_feed_with_ssl_fallback(url):
    """
    Parse RSS feed with SSL certificate fallback for problematic feeds.
    First tries with SSL verification, then falls back to requests with SSL disabled.
    """
    try:
        # First attempt: Standard parsing with SSL verification
        parsed = feedparser.parse(url)
        if not parsed.bozo or 'certificate' not in str(parsed.bozo_exception).lower():
            return parsed
    except Exception as e:
        print(f"  ⚠️ Standard parsing failed: {e}")
    
    try:
        # Second attempt: Use requests with SSL verification disabled
        print(f"  🔓 Retrying with SSL certificate bypass using requests...")
        
        # Disable SSL warnings
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        
        # Fetch content with requests (no SSL verification)
        response = requests.get(url, verify=False, timeout=30)
        response.raise_for_status()
        
        # Parse the content with feedparser
        parsed = feedparser.parse(response.content)
        if not parsed.bozo:
            print(f"  ✅ Successfully parsed with SSL bypass")
            return parsed
        else:
            print(f"  ⚠️ SSL bypass also failed: {parsed.bozo_exception}")
            return parsed
            
    except Exception as e:
        print(f"  ❌ SSL bypass also failed: {e}")
        # Return empty feed object
        return type('obj', (object,), {'entries': [], 'bozo': True, 'bozo_exception': e})()

def _process_entry(entry, source):
    """Helper function to process a single feedparser entry and return structured data."""
    link = entry.get("link")
    published_dt = None
    
    # --- IMPROVED DATE PARSING LOGIC ---
    try:
        # 1. Try feedparser's built-in parser first (it's fast)
        if hasattr(entry, 'published_parsed') and entry.published_parsed:
            published_dt = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
        else:
            raise AttributeError("No published_parsed attribute")
            
    except (TypeError, AttributeError, ValueError):
        # 2. feedparser failed, try dateutil.parser on the raw string
        try:
            published_at_str = entry.get("published", entry.get("pubDate", ""))
            if not published_at_str:
                print(f"  ⚠️ No date string found for '{entry.get('title', 'Unknown')[:50]}...', using current time.")
                # Use current time as fallback instead of skipping
                published_dt = datetime.now(timezone.utc)
            else:
                # dateutil.parser with fuzzy=True to handle malformed dates
                # This will try to extract date/time even from messy strings
                published_dt = date_parse(published_at_str, fuzzy=True, ignoretz=False)
                
                # Ensure the datetime is "aware" (has a timezone)
                if published_dt.tzinfo is None:
                    # If no timezone, assume UTC as a safe default
                    published_dt = published_dt.replace(tzinfo=timezone.utc)
                else:
                    # If it has a timezone (like +0200), convert it to UTC
                    published_dt = published_dt.astimezone(timezone.utc)
                    
        except (ValueError, OverflowError, TypeError) as e:
            # 3. Both parsers failed. Use current time as fallback
            print(f"  ⚠️ Could not parse date '{published_at_str}' for '{entry.get('title', 'Unknown')[:50]}...'. Error: {e}. Using current time.")
            published_dt = datetime.now(timezone.utc)
    # --- END OF IMPROVED DATE LOGIC ---

    # Validate that we have a proper datetime object
    if not isinstance(published_dt, datetime):
        print(f"  ⚠️ Invalid date object for '{entry.get('title', 'Unknown')[:50]}...'. Using current time.")
        published_dt = datetime.now(timezone.utc)

    published_iso = published_dt.isoformat()
    content = entry.get("summary", "") or entry.get("description", "")

    return {
        "id": generate_id(link, published_iso),
        "source": source,
        "title_original": entry.get("title", "No Title"),
        "title_english": "",
        "summary_english": "",
        "content": content,
        "link": link,
        "published_at": published_iso,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def parse_feeds_with_new_feed_detection(existing_sources, lookback_days: int = 1):
    """
    Parses RSS feeds, treating feeds not present in existing_sources as an initial run
    (collecting all their items), while collecting recent items for existing feeds.
    
    Args:
        existing_sources: Set of source names already in the database
        lookback_days: Number of days to look back (default: 1 = today only)
    """
    feeds = read_csv_from_gcs("feeds.csv")
    today = datetime.now(timezone.utc).date()
    cutoff_date = today - timedelta(days=lookback_days - 1)
    all_news = []
    
    print(f"Found {len(feeds)} feeds to parse with new feed detection.")
    print(f"Collecting articles from {cutoff_date.isoformat()} to {today.isoformat()} ({lookback_days} days)")
    
    for source, url in feeds:
        try:
            # Strip whitespace from URL
            url = url.strip()
            print(f"Parsing {source}: {url}")
            parsed = parse_feed_with_ssl_fallback(url)
            
            if parsed.bozo:
                bozo_str = str(parsed.bozo_exception)
                print(f"  ⚠️ Warning: Feed '{source}' may be ill-formed. Bozo exception: {bozo_str[:100]}")
                
                # Check if it's a critical error that prevents parsing
                if "403" in bozo_str or "Forbidden" in bozo_str:
                    print(f"  ❌ Feed '{source}' is blocked (403 Forbidden) - skipping")
                    continue
                elif "text/html" in bozo_str:
                    print(f"  ❌ Feed '{source}' returns HTML instead of RSS - skipping")
                    continue
                elif "mismatched tag" in bozo_str.lower():
                    print(f"  ℹ️ Feed '{source}' has mismatched XML tags - will try to process anyway")
                elif "undefined entity" in bozo_str.lower():
                    print(f"  ℹ️ Feed '{source}' has undefined XML entities - will try to process anyway")
                elif "us-ascii" in bozo_str.lower() or "encoding" in bozo_str.lower():
                    print(f"  ℹ️ Feed '{source}' has encoding issues - will try to process anyway")
                
            # Check if we got any entries despite bozo flag
            if not parsed.entries:
                print(f"  ❌ No entries found in feed '{source}' - skipping")
                continue
                
            print(f"  Found {len(parsed.entries)} entries")
            
            is_new_feed = source not in existing_sources
            if is_new_feed:
                print(f"  🆕 New feed detected: '{source}' - processing recent items ({lookback_days} days).")
            
            for entry in parsed.entries:
                try:
                    entry_data = _process_entry(entry, source)
                    
                    # _process_entry now always returns a valid entry (with fallback dates)
                    if entry_data is None:
                        continue
                    
                    # Filter by date range for both new and existing feeds
                    try:
                        published_date_obj = datetime.fromisoformat(entry_data["published_at"]).date()
                        
                        # Check if article is within lookback period
                        if published_date_obj >= cutoff_date and published_date_obj <= today:
                            all_news.append(entry_data)
                        else:
                            print(f"  📅 Skipping article outside date range: {entry_data['title_original'][:50]}... ({published_date_obj})")
                    except (ValueError, KeyError) as e:
                        print(f"  ⚠️ Error processing date for '{entry_data.get('title_original', 'Unknown')[:50]}...': {e}")
                        continue
                        
                except Exception as e:
                    print(f"  ⚠️ Error processing entry from {source}: {e}")
                    continue
                
        except Exception as e:
            print(f"  ❌ Error parsing feed {source}: {e}")
            import traceback
            traceback.print_exc()
            continue
    
    print(f"\n✅ Finished parsing. Collected {len(all_news)} articles in total.")
    return all_news