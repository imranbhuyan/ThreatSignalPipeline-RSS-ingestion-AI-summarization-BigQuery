import os
from google.cloud import bigquery
from google.api_core.exceptions import GoogleAPICallError
from typing import List, Dict, Set, Any

# --- BigQuery Configuration ---
GCP_PROJECT_ID = os.environ.get("GCP_PROJECT_ID")
BIGQUERY_DATASET_ID = os.environ.get("BIGQUERY_DATASET_ID")
BIGQUERY_TABLE_ID = "news"

# Initialize the BigQuery client
try:
    if not GCP_PROJECT_ID or not BIGQUERY_DATASET_ID:
        raise EnvironmentError("GCP_PROJECT_ID and BIGQUERY_DATASET_ID environment variables must be set.")
    
    client = bigquery.Client(project=GCP_PROJECT_ID)
    TABLE_REF = f"{GCP_PROJECT_ID}.{BIGQUERY_DATASET_ID}.{BIGQUERY_TABLE_ID}"
    print(f"BigQuery client initialized for table: {TABLE_REF}")

except EnvironmentError as e:
    print(f"Configuration Error: {e}")
    client = None
    TABLE_REF = None
except Exception as e:
    print(f"Error initializing BigQuery client: {e}")
    client = None
    TABLE_REF = None

def init_db() -> None:
    """
    Ensures the dataset and 'news' table exist in BigQuery.
    """
    if not client:
        print("BigQuery client not initialized. Skipping DB initialization.")
        return

    try:
        dataset_ref = f"{GCP_PROJECT_ID}.{BIGQUERY_DATASET_ID}"
        dataset = bigquery.Dataset(dataset_ref)
        dataset.location = "US"
        client.create_dataset(dataset, exists_ok=True)
        print(f"Dataset '{BIGQUERY_DATASET_ID}' is ready.")

        schema = [
            bigquery.SchemaField("id", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("source", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("title_original", "STRING"),
            bigquery.SchemaField("title_english", "STRING"),
            bigquery.SchemaField("summary_english", "STRING"),
            bigquery.SchemaField("content", "STRING"),
            bigquery.SchemaField("link", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("published_at", "TIMESTAMP"),
            bigquery.SchemaField("collected_at", "TIMESTAMP"),
            bigquery.SchemaField("is_relevant", "BOOLEAN"),
        ]

        table = bigquery.Table(TABLE_REF, schema=schema)
        client.create_table(table, exists_ok=True)
        print(f"Table '{TABLE_REF}' is ready.")

    except GoogleAPICallError as e:
        print(f"BigQuery API error during initialization: {e}")
    except Exception as e:
        print(f"An unexpected error occurred during DB initialization: {e}")


def insert_news(entry: Dict[str, Any]) -> None:
    """
    Inserts a single news entry into the BigQuery table using a standard INSERT DML query.
    This function is "defensive" and will only insert columns that exist in the schema_map,
    safely ignoring extra keys like 'embedding'.
    """
    if not client:
        print("BigQuery client not initialized. Skipping insert.")
        return
        
    if not entry:
        print("Cannot insert an empty entry.")
        return

    schema_map = {
        "id": "STRING",
        "source": "STRING",
        "title_original": "STRING",
        "title_english": "STRING",
        "summary_english": "STRING",
        "content": "STRING",
        "link": "STRING",
        "published_at": "TIMESTAMP",
        "collected_at": "TIMESTAMP",
        "is_relevant": "BOOL",
    }

    try:
        # Create a clean copy to avoid modifying the original
        entry_copy = entry.copy()
        
        # 1. Ensure 'is_relevant' is present and correctly typed as Python bool
        is_relevant_value = entry_copy.get("is_relevant")
        
        if isinstance(is_relevant_value, bool):
            entry_copy["is_relevant"] = is_relevant_value
        elif isinstance(is_relevant_value, str):
            entry_copy["is_relevant"] = is_relevant_value.lower() in ['true', '1', 'yes', 'on']
        elif isinstance(is_relevant_value, (int, float)):
            entry_copy["is_relevant"] = bool(is_relevant_value) and is_relevant_value != 0
        elif is_relevant_value is None:
            entry_copy["is_relevant"] = False
        else:
            entry_copy["is_relevant"] = False 
        
        # Ensure it's a proper Python bool (not numpy.bool_ or similar)
        entry_copy["is_relevant"] = bool(entry_copy["is_relevant"])
        
        print(f"  🔍 is_relevant value: {entry_copy['is_relevant']} (type: {type(entry_copy['is_relevant']).__name__})")

        # 2. Filter the entry to *only* include keys that are in our schema_map
        columns_to_insert = [col for col in schema_map.keys() if col in entry_copy]
        
        if not columns_to_insert:
            print("  ⚠️ Warning: No valid columns found to insert.")
            return

        # 3. Build query strings ONLY from the filtered list
        column_str = ", ".join(f"`{col}`" for col in columns_to_insert)
        param_str = ", ".join(f"@{col}" for col in columns_to_insert)

        query = f"""
            INSERT INTO `{TABLE_REF}` ({column_str})
            VALUES ({param_str})
        """
        
        # 4. Create query parameters ONLY for the filtered list
        query_params = []
        for col in columns_to_insert:
            value = entry_copy[col]
            param_type = schema_map[col]
            
            # Special handling for BOOL type - ensure it's a Python bool
            if param_type == "BOOL" and value is not None:
                value = bool(value)
            
            query_params.append(
                bigquery.ScalarQueryParameter(col, param_type, value)
            )

        job_config = bigquery.QueryJobConfig(query_parameters=query_params)
        client.query(query, job_config=job_config).result()
        print(f"Successfully inserted news item {entry_copy.get('id', 'N/A')[:10]}...")

    except GoogleAPICallError as e:
        print(f"Failed to insert news item {entry.get('id')} into BigQuery using DML: {e}")
        print(f"Debug - columns: {columns_to_insert}")
        print(f"Debug - is_relevant value: {entry_copy.get('is_relevant')} (type: {type(entry_copy.get('is_relevant'))})")
    except Exception as e:
        print(f"An unexpected error occurred during insert_news for item {entry.get('id')}: {e}")
        import traceback
        traceback.print_exc()


def get_existing_news_ids() -> Set[str]:
    """Fetches all unique news IDs from the BigQuery table."""
    if not client:
        return set()
    
    query = f"SELECT id FROM `{TABLE_REF}`"
    try:
        query_job = client.query(query)
        return {row.id for row in query_job}
    except GoogleAPICallError as e:
        print(f"Failed to get existing news IDs from BigQuery: {e}")
        return set()

def get_existing_news_sources() -> Set[str]:
    """Fetches all unique news sources from the BigQuery table."""
    if not client:
        return set()
        
    query = f"SELECT DISTINCT source FROM `{TABLE_REF}`"
    try:
        query_job = client.query(query)
        return {row.source for row in query_job}
    except GoogleAPICallError as e:
        print(f"Failed to get existing news sources from BigQuery: {e}")
        return set()


def get_news_without_summaries(limit: int = 300) -> List[Dict[str, Any]]:
    """Gets news items from BigQuery that don't have a summary yet."""
    if not client:
        return []
        
    query = f"""
        SELECT id, source, title_original, content, link, published_at, collected_at
        FROM `{TABLE_REF}`
        WHERE summary_english IS NULL OR summary_english = '' OR summary_english = 'Summary generation failed.'
        ORDER BY published_at DESC
        LIMIT @limit
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("limit", "INT64", limit)
        ]
    )
    try:
        query_job = client.query(query, job_config=job_config)
        return [dict(row) for row in query_job]
    except GoogleAPICallError as e:
        print(f"Failed to get news without summaries from BigQuery: {e}")
        return []


def update_news_summary(news_id: str, title_english: str, summary_english: str) -> None:
    """
    Updates a specific news item in BigQuery with a title and summary.
    """
    if not client:
        print("BigQuery client not initialized. Skipping update.")
        return

    query = f"""
        MERGE `{TABLE_REF}` T
        USING (SELECT @news_id AS id) S
        ON T.id = S.id
        WHEN MATCHED THEN
            UPDATE SET
                title_english = @title_english,
                summary_english = @summary_english
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("news_id", "STRING", news_id),
            bigquery.ScalarQueryParameter("title_english", "STRING", title_english),
            bigquery.ScalarQueryParameter("summary_english", "STRING", summary_english),
        ]
    )
    try:
        client.query(query, job_config=job_config).result()
        print(f"Successfully updated summary for news ID {news_id[:10]}...")
    except GoogleAPICallError as e:
        print(f"Failed to update summary for news ID {news_id} in BigQuery: {e}")