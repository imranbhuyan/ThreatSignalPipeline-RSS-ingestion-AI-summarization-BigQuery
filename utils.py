from urllib.parse import urlparse, urlunparse

def normalize_url(url: str) -> str:
    """
    Normalizes a URL to make it consistent for ID generation.
    - Removes scheme (http/https)
    - Removes 'www.' prefix
    - Removes common tracking parameters
    - Removes trailing slashes
    """
    if not url:
        return ""
    
    try:
        # Pre-process to ensure a scheme is present for parsing
        if not url.startswith(('http://', 'https://')):
            url = 'http://' + url

        parsed = urlparse(url)
        
        # Remove 'www.' from the domain
        netloc = parsed.netloc.lower()
        if netloc.startswith('www.'):
            netloc = netloc[4:]
            
        # Clean path: remove trailing slash
        path = parsed.path.rstrip('/')
        
        # Reconstruct without query parameters or fragment
        # This is a strong normalization. If query params are important
        # for uniqueness, this logic should be adjusted. For news articles,
        # they are usually for tracking.
        clean_url = f"{netloc}{path}"
        
        return clean_url
    except Exception:
        # Fallback for malformed URLs
        return url.lower().strip().rstrip('/')