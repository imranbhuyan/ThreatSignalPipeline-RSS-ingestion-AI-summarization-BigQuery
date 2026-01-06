import functions_framework
from flask import Request
from functools import wraps
import time
import concurrent.futures
import numpy as np 

from feed_parser import parse_feeds_with_new_feed_detection
from gemini_summarizer import (
    generate_summary_and_title, translate_title_to_english, is_english, 
    is_article_relevant, get_text_embeddings
)
from slack_notifier import post_news_to_slack
from database import (
    init_db, insert_news, get_news_without_summaries, 
    update_news_summary, get_existing_news_ids, get_existing_news_sources
)

# --- NEW FUNCTIONS ADDED FOR SEMANTIC DEDUPLICATION ---
def cosine_similarity(v1, v2):
    """Calculates the cosine similarity between two vectors."""
    if not isinstance(v1, np.ndarray): v1 = np.array(v1)
    if not isinstance(v2, np.ndarray): v2 = np.array(v2)
    
    # Check for invalid vectors to prevent division by zero
    if v1.shape != v2.shape or np.linalg.norm(v1) == 0 or np.linalg.norm(v2) == 0:
        return 0.0
    
    return np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2))

def deduplicate_semantically(items, similarity_threshold=0.95):
    """
    Removes semantic duplicates from a list of news items based on title embeddings.
    """
    if len(items) < 2:
        return items

    print(f"\n🔬 Starting semantic deduplication for {len(items)} items...")
    
    # Use title + content to get a more accurate embedding
    texts_for_embedding = [
        item['title_original'] + " " + (item.get('content', ''))[:500] 
        for item in items
    ]
    embeddings = get_text_embeddings(texts=texts_for_embedding)

    for i, item in enumerate(items):
        item['embedding'] = embeddings[i]

    valid_items = [item for item in items if item.get('embedding')]
    if len(valid_items) < len(items):
        print(f"⚠️ Could not generate embeddings for {len(items) - len(valid_items)} items.")

    if len(valid_items) < 2:
        # Clean up embeddings before returning
        for item in valid_items:
            if 'embedding' in item:
                del item['embedding']
        return valid_items

    unique_items = []
    indices_to_discard = set()

    for i in range(len(valid_items)):
        if i in indices_to_discard:
            continue
        
        unique_items.append(valid_items[i])
        
        for j in range(i + 1, len(valid_items)):
            if j in indices_to_discard:
                continue
            
            similarity = cosine_similarity(valid_items[i]['embedding'], valid_items[j]['embedding'])
            
            if similarity > similarity_threshold:
                indices_to_discard.add(j)
                print(f"   - Found duplicate: '{valid_items[j]['title_original'][:50]}...' is similar to '{valid_items[i]['title_original'][:50]}...' (Score: {similarity:.2f})")

    print(f"✅ Semantic deduplication complete. Reduced {len(items)} items to {len(unique_items)}.")
    
    # Clean up embeddings from all items before returning
    for item in valid_items:
        if 'embedding' in item:
            del item['embedding']
    
    return unique_items


def retry_with_backoff(retries=3, initial_delay=15, multiplier=2.5):
    """
    A decorator for retrying a function with exponential backoff.
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            item = args[0]
            for attempt in range(retries):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    delay = initial_delay * (multiplier ** attempt)
                    item_id = item.get("id") or item.get("title_original", "Unknown")
                    print(f"❌ Error on attempt {attempt + 1}/{retries} for item '{str(item_id)[:50]}...': {e}")
                    if attempt < retries - 1:
                        print(f"⏳ Retrying in {delay:.2f} seconds...")
                        time.sleep(delay)
                    else:
                        print(f"🚫 All {retries} attempts failed for item '{str(item_id)[:50]}...'.")

            # Fallback return logic
            if func.__name__ == '_process_single_pending_item':
                return (item["id"], item.get("title_original", "Title not found"), "Summary generation failed after retries")
            elif func.__name__ == '_process_single_item_with_ai':
                item["title_english"] = item["title_original"]
                item["summary_english"] = "Summary generation failed after retries"
                return item
            elif func.__name__ == '_check_relevance':
                return None
            else:
                 return None
        return wrapper
    return decorator

@retry_with_backoff(retries=3, initial_delay=5, multiplier=2)
def _check_relevance(item):
    """Worker function to check if a single article is relevant."""
    if is_article_relevant(item["title_original"], item["content"]):
        item["is_relevant"] = True
        return item
    return None

@retry_with_backoff(retries=3, initial_delay=15, multiplier=2.5)
def _process_single_item_with_ai(item):
    """
    This function processes a single item with translation and summary generation.
    """
    title = item["title_original"]
    content = item["content"]
    english = is_english(title)
    
    try:
        if english:
            item["title_english"] = title
            print(f"🔤 Title appears to be in English: {title[:50]}...")
        else:
            print(f"🌍 Translating title to English: {title[:50]}...")
            item["title_english"] = translate_title_to_english(title)
            print(f"✅ Title translated: {item['title_english'][:50]}...")
        
        translated_title = item["title_english"]
        print(f"📄 Generating 3-4 line summary for: {translated_title[:50]}...")
        item["summary_english"] = generate_summary_and_title(translated_title, content)
        print(f"✅ Summary generated: {item['summary_english'][:100]}...")
    
    except Exception as e:
        print(f"❌ Error processing item: {e}")
        item["title_english"] = title
        item["summary_english"] = "Summary generation failed"

    return item

def process_news(items, use_ai_summarization=True):
    """Processes a list of news items concurrently using a ThreadPoolExecutor."""
    print(f"Processing {len(items)} news items...")
    
    if use_ai_summarization:
        print("🤖 AI summarization ENABLED - processing concurrently with 10 threads")
        
        processed_items = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            future_to_item = executor.map(_process_single_item_with_ai, items)
            processed_items = list(future_to_item)

        print("\n=== AI Processing Complete. Inserting into DB... ===")
        for item in processed_items:
            # Ensure is_relevant exists
            if "is_relevant" not in item:
                item["is_relevant"] = False
            
            # Remove embedding if it exists
            if 'embedding' in item:
                del item['embedding']
            
            insert_news(item)
            # Only post relevant items to Slack
            if item.get("is_relevant", False):
                post_news_to_slack(item)
    else:
        print("⚡ AI summarization DISABLED - storing with title translation only.")
        for i, item in enumerate(items):
            print(f"Processing item {i+1}/{len(items)}: {item['title_original'][:50]}...")
            
            item["title_english"] = item["title_original"]
            item["summary_english"] = ""
            item["is_relevant"] = False
            
            # Remove embedding if it exists
            if 'embedding' in item:
                del item['embedding']
            
            insert_news(item)

@retry_with_backoff(retries=3, initial_delay=15, multiplier=2.5)
def _process_single_pending_item(item):
    """Handles AI processing for one pending item and returns data for DB update."""
    print(f"Generating summary for: {item['title_original'][:50]}...")
    title_original = item["title_original"]
    content = item["content"]
    try:
        if is_english(title_original):
            title_english = title_original
        else:
            title_english = translate_title_to_english(title_original)
        
        summary_english = generate_summary_and_title(title_english, content)
        print(f"✅ Summary generated for: {title_original[:50]}...")
        return (item["id"], title_english, summary_english)

    except Exception as e:
        print(f"❌ Error processing pending item {item['id']}: {e}")
        raise e


def process_pending_summaries():
    """Processes pending summaries concurrently using a ThreadPoolExecutor."""
    pending_items = get_news_without_summaries()
    
    if not pending_items:
        print("✅ All news items already have summaries!")
        return "No pending items to summarize."
    
    print(f"📄 Found {len(pending_items)} items without summaries. Processing concurrently...")
    
    results_for_update = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        future_to_item = executor.map(_process_single_pending_item, pending_items)
        results_for_update = list(future_to_item)

    print("\n=== AI Processing Complete. Updating database... ===")
    for result in results_for_update:
        if result:
            item_id, title_english, summary_english = result
            update_news_summary(item_id, title_english, summary_english)
            
    return f"Processed {len(pending_items)} pending summaries."


@functions_framework.http
def run_news_job(request: Request):
    params = request.get_json(silent=True) or {}
    mode = params.get("mode", "daily_run")
    lookback_days = params.get("lookback_days", 1) 

    init_db()

    if mode == "summarize_pending":
        print("📄 SUMMARIZE PENDING MODE")
        result_message = process_pending_summaries()
        return (result_message, 200)

    # --- 1. News Collection (RSS Feeds Only) ---
    print("📰 Collecting news from RSS feeds...")
    print(f"📅 Lookback period: {lookback_days} day(s)")
    
    existing_sources = get_existing_news_sources()
    news_items = parse_feeds_with_new_feed_detection(existing_sources, lookback_days=lookback_days)

    if not news_items:
        print("No new news found from sources.")
        return ("No new news items found to process.", 200)

    # --- 2. Deduplication against Database ---
    unique_items_map = {item['id']: item for item in news_items}
    unique_news_items = list(unique_items_map.values())
    print(f"📊 Collected {len(news_items)} total items ({len(unique_news_items)} unique).")

    print("🔍 Checking against existing news in BigQuery...")
    existing_ids = get_existing_news_ids()
    new_items = [item for item in unique_news_items if item["id"] not in existing_ids]
    
    if not new_items:
        print("✅ No new items to process after checking database.")
        return ("No new items to process. All items were already in the database.", 200)
    print(f"Found {len(new_items)} new items to process.")

    # --- 3. Semantic Deduplication ---
    semantically_unique_items = deduplicate_semantically(new_items)
    
    # Find discarded items
    unique_item_ids = {item['id'] for item in semantically_unique_items}
    discarded_items = [item for item in new_items if item['id'] not in unique_item_ids]

    if discarded_items:
        print(f"Inserting {len(discarded_items)} items marked as semantic duplicates into DB.")
        for item in discarded_items:
            item["summary_english"] = "Semantic duplicate"
            item["is_relevant"] = False
            if 'embedding' in item:
                del item['embedding']
            insert_news(item)

    if not semantically_unique_items:
        print("✅ No new, unique items to process after semantic check.")
        return ("No new, unique items to process after semantic deduplication.", 200)
    
    print(f"✅ Semantic deduplication complete. {len(semantically_unique_items)} unique items remain.")
    
    # --- 4. AI-Powered Relevance Filtering ---
    print("\n🤖 Filtering for relevant articles about cybersecurity frameworks...")
    relevant_items = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        results = executor.map(_check_relevance, semantically_unique_items)
        relevant_items = [item for item in results if item is not None]

    if not relevant_items:
        print("✅ No articles about cybersecurity frameworks found in this batch.")
        print(f"Processing {len(semantically_unique_items)} non-relevant items (no summaries needed)...")
        for item in semantically_unique_items:
            item["is_relevant"] = False
        process_news(semantically_unique_items, use_ai_summarization=False)
        return ("No relevant news items found, non-relevant items stored without summaries.", 200)
        
    print(f"✅ Found {len(relevant_items)} relevant articles to summarize and post.")

    # --- 5. Process and Post Relevant Articles ---
    MAX_ROWS_TO_PROCESS = 1000
    relevant_items_to_process = relevant_items[:MAX_ROWS_TO_PROCESS]

    # Process non-relevant items
    relevant_ids = set(item['id'] for item in relevant_items_to_process)
    non_relevant_items = [item for item in semantically_unique_items if item['id'] not in relevant_ids]
    if non_relevant_items:
        print(f"Processing {len(non_relevant_items)} non-relevant items (no summaries needed)...")
        for item in non_relevant_items:
            item["is_relevant"] = False
        process_news(non_relevant_items, use_ai_summarization=False)

    # Process relevant items
    for item in relevant_items_to_process:
        item["is_relevant"] = True
    
    process_news(relevant_items_to_process, use_ai_summarization=True)
    
    return (f"RSS-only job '{mode}' completed. Posted {len(relevant_items_to_process)} relevant articles to Slack.", 200)