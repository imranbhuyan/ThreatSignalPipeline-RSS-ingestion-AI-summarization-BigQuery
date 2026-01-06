import os
import requests

# Load configuration from environment variables for better security and flexibility in cloud environments.
# The `os.environ.get()` method safely returns None if the variable is not set.
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL")
# Correctly interpret common string values for boolean environment variables.
SLACK_ENABLED = os.environ.get("SLACK_ENABLED", "false").lower() in ("true", "1", "t", "yes")

def post_news_to_slack(news_item: dict):
    """
    Posts a formatted news item to a Slack channel via a webhook.

    The function checks if Slack notifications are enabled and if a webhook URL is provided.
    It constructs a message from the news item and handles potential network errors gracefully.

    Args:
        news_item: A dictionary containing news details like title, summary, and link.
    """
    if not SLACK_ENABLED:
        # Silently exit if Slack notifications are disabled.
        return
        
    if not SLACK_WEBHOOK_URL:
        print("Warning: SLACK_ENABLED is true, but SLACK_WEBHOOK_URL is not set. Cannot post to Slack.")
        return

    # Safely get item details with fallbacks for missing keys.
    title = news_item.get("title_english") or news_item.get("title_original", "No Title Provided")
    source = news_item.get("source", "No source available")
    summary = news_item.get("summary_english", "No summary available.")
    link = news_item.get("link")

    # Format the message for Slack's Block Kit for better readability.
    # Using a simple text message as a fallback.
    text_message = f"*{title}*\n\n*Source: {source}*\n{summary}"
    if link:
        text_message += f"\n<{link}|Read more>"

    payload = {"text": text_message}

    try:
        # It's crucial to set a timeout for any external network request.
        response = requests.post(SLACK_WEBHOOK_URL, json=payload, timeout=10)

        # Check if the request was successful. Slack returns a 200 OK on success.
        if response.status_code != 200:
            print(f"Error posting to Slack: Received status code {response.status_code}")
            print(f"Response body: {response.text}")
            
    except requests.exceptions.RequestException as e:
        # Catches connection errors, timeouts, etc.
        print(f"Failed to post message to Slack due to a network error: {e}")
    except Exception as e:
        # Catch any other unexpected errors during the process.
        print(f"An unexpected error occurred while trying to post to Slack: {e}")
