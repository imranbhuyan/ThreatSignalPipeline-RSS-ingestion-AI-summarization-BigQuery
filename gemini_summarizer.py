import os
import vertexai
from vertexai.generative_models import GenerativeModel
from vertexai.language_models import TextEmbeddingModel # <-- ADDED for embeddings
from langdetect import detect
from typing import List # <-- ADDED for type hinting

# --- Configuration for Vertex AI ---
# Get project and region from environment variables. These are required.
GCP_PROJECT_ID = os.environ.get("GCP_PROJECT_ID")
GCP_REGION = "europe-north1"

# --- Initialize Vertex AI and the Gemini Models ---
# This setup happens once when the service starts.
try:
    if not GCP_PROJECT_ID:
        raise EnvironmentError("GCP_PROJECT_ID environment variable must be set.")
    
    # The SDK automatically uses the service account credentials from the environment.
    vertexai.init(project=GCP_PROJECT_ID, location=GCP_REGION)
    
    # Renamed 'model' to 'generative_model' for clarity
    generative_model = GenerativeModel("gemini-2.5-flash-latest") 
    print("Vertex AI client initialized successfully for Gemini 1.5 Flash.")

    # ADDED: Initialize the model for getting text embeddings
    embedding_model = TextEmbeddingModel.from_pretrained("text-embedding-004")
    print("Vertex AI client initialized successfully for Text Embedding Model.")


except Exception as e:
    print(f"Fatal Error: Could not initialize Vertex AI client: {e}")
    generative_model = None
    embedding_model = None # <-- ADDED


def is_english(text: str) -> bool:
    """Detects if the provided text is in English."""
    if not text or not isinstance(text, str) or not text.strip():
        return False
    try:
        # Use a more conservative approach - only consider it English if we're very confident
        detected_lang = detect(text)
        is_eng = detected_lang == "en"
        print(f"  🔍 Language detection: '{text[:30]}...' -> {detected_lang} (English: {is_eng})")
        return is_eng
    except Exception as e:
        # If language detection fails, assume it's not English and translate it
        print(f"  ⚠️ Language detection failed: {e} - assuming non-English")
        return False

def _call_gemini_api(prompt: str) -> str:
    """
    Makes a simple, robust call to the Gemini API using the Vertex AI SDK.
    The SDK handles authentication, retries, and errors automatically.
    """
    # Using the renamed 'generative_model' variable
    if not generative_model:
        raise RuntimeError("Vertex AI generative_model is not initialized. Check startup logs for errors.")

    try:
        # This one line handles everything: authentication, request, response parsing.
        response = generative_model.generate_content(prompt)
        
        # Safely extract the text from the response
        return response.text.strip()
        
    except Exception as e:
        # The SDK will raise an exception on repeated failures or invalid input.
        print(f"An error occurred while calling the Gemini API: {e}")
        return "" # Return an empty string on failure

# --- NEW FUNCTION ADDED ---
def get_text_embeddings(texts: List[str]) -> List[List[float]]:
    """
    Generates vector embeddings for a list of text strings.

    Args:
        texts: A list of strings to be embedded.

    Returns:
        A list of embeddings, where each embedding is a list of floats.
    """
    if not embedding_model:
        raise RuntimeError("Vertex AI embedding model is not initialized.")
    try:
        # The API is optimized for batching; sending a list is efficient.
        response = embedding_model.get_embeddings(texts)
        return [embedding.values for embedding in response]
    except Exception as e:
        print(f"An error occurred while generating embeddings: {e}")
        # Return a list of empty lists with the correct length to prevent crashes
        return [[] for _ in texts]

def is_article_relevant(title: str, content: str) -> bool:
    """
    Uses Gemini to determine if an article is relevant to cybersecurity frameworks.
    Returns True if relevant, False otherwise.
    """
    # Truncate content to avoid overly long prompts and save costs
    content_snippet = (content or "")[:2000]

    prompt = f"""
Analyze the following cybersecurity article title and content snippet.

Your task is to determine if the article is primarily about:

1. A significant update, release, or regulatory development related to a cybersecurity or data protection framework, such as NIS2, DORA, GDPR, ISO 27001, ISO 27002, ISO 27005, ISO 27701, ISO 22301, ISO 31000, NIST CSF, ENISA guidelines, or similar recognized standards/frameworks.

2. Official security advisories, vulnerability bulletins, or incident reports published by CERTs, CSIRTs, or national cybersecurity authorities (e.g., CISA, NCSC, ANSSI, CERT-EU, etc.).

**Include if:**
- The article announces, explains, or analyzes an update, revision, or new release of a cybersecurity framework, regulation, or standard.
- It reports official advisories or vulnerability disclosures from government or CERT/CSIRT sources.
- It covers implementation deadlines, compliance obligations, or enforcement actions tied to these frameworks.
- It highlights new or revised technical guidance or best practices issued by recognized authorities.

**Exclude if:**
- The content is a webinar, training, event, or marketing announcement.
- It is general cybersecurity news, breach reports, or company-specific incidents not related to frameworks or CERT advisories.
- It is an opinion piece, educational blog, or summary not tied to a recent or official update.
- It refers to outdated or historical framework updates (older than one year).
- It focuses on vendor products, commercial tools, or consultancy promotions.

**Respond with only a single word:**
YES — if the article meets the inclusion criteria.  
NO — otherwise.


Title: {title}
Content: {content_snippet}
"""
    response = _call_gemini_api(prompt)
    
    # Check if the response is exactly "YES"
    is_relevant = response.upper() == "YES"
    print(f"Relevance check for '{title[:50]}...': {is_relevant} (Response: '{response}')")
    return is_relevant


def generate_summary_and_title(title: str, content: str) -> str:
    """Generates a detailed, informative summary for a news article."""
    prompt = f"""You are a cybersecurity analyst assistant. Your task is to provide a detailed and informative summary of the following news article.

Instructions:
1.  Generate a summary in English that is a solid paragraph (between 4 and 6 sentences long).
2.  Start with the most critical information.
3.  Identify the key takeaways, affected technologies or organizations, and the potential impact.
4.  Do not just rephrase the content; synthesize the information into a clear, concise, and comprehensive overview.
5.  Maintain a professional and objective tone.

Title: {title}

Content:
{content}
"""
    summary = _call_gemini_api(prompt)
    return summary or "Summary generation failed."


def translate_title_to_english(title: str) -> str:
    """Translates a title to English."""
    prompt = f"""Translate the following title to English. 
If the title is already in English, return it unchanged.
Only return the translated title, nothing else.

Title: {title}"""
    
    translated_title = _call_gemini_api(prompt)
    return translated_title or title # Fallback to the original title on failure