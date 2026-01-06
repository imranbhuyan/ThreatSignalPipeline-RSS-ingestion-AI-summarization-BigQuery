import os
import csv
import io
from google.cloud import storage
from google.api_core.exceptions import NotFound
from typing import List, Tuple
from typing import Set

# Get the bucket name from an environment variable
GCS_BUCKET_NAME = os.environ.get("GCS_BUCKET_NAME")

# Initialize the GCS client. This will use the service account
# credentials automatically when running on Google Cloud.
try:
    if not GCS_BUCKET_NAME:
        raise EnvironmentError("GCS_BUCKET_NAME environment variable must be set.")
    storage_client = storage.Client()
    bucket = storage_client.bucket(GCS_BUCKET_NAME)
    print(f"GCS client initialized for bucket: {GCS_BUCKET_NAME}")
except EnvironmentError as e:
    print(f"Configuration Error: {e}")
    bucket = None
except Exception as e:
    print(f"Error initializing GCS client: {e}")
    bucket = None

def read_ids_from_gcs(file_name: str) -> Set[str]:
    """
    Reads a plain text file from GCS where each line is an ID.

    Args:
        file_name: The name of the text file in the GCS bucket (e.g., "id_list.txt").

    Returns:
        A set of IDs for efficient lookups.
        Returns an empty set if the file cannot be read.
    """
    if not bucket:
        print("GCS bucket not initialized. Cannot read ID list.")
        return set()

    try:
        blob = bucket.blob(file_name)
        id_data = blob.download_as_text()

        # Split the text by newlines, strip whitespace from each line,
        # and filter out any empty lines that might exist.
        ids = {line.strip() for line in id_data.splitlines() if line.strip()}
        
        print(f"Successfully read {len(ids)} unique IDs from '{file_name}'.")
        return ids

    except NotFound:
        print(f"Error: The file '{file_name}' was not found in bucket '{GCS_BUCKET_NAME}'.")
        return set()
    except Exception as e:
        print(f"An unexpected error occurred while reading '{file_name}' from GCS: {e}")
        return set()

def read_csv_from_gcs(file_name: str) -> List[Tuple[str, str]]:
    """
    Reads a two-column CSV file from Google Cloud Storage.

    Args:
        file_name: The name of the CSV file in the GCS bucket (e.g., "feeds.csv").

    Returns:
        A list of tuples, where each tuple represents a row from the CSV.
        Returns an empty list if the file cannot be read or is not found.
    """
    if not bucket:
        print("GCS bucket not initialized. Cannot read CSV.")
        return []

    try:
        blob = bucket.blob(file_name)
        # Download the file contents as a string
        csv_data = blob.download_as_text()

        # Use io.StringIO to treat the string as an in-memory file
        csv_file = io.StringIO(csv_data)
        reader = csv.reader(csv_file)
        
        # Parse the CSV data, skipping any potential header row
        data = []
        for row in reader:
            if len(row) == 2 and row[0].lower() not in ['source', 'name']:
                data.append((row[0], row[1]))
        return data

    except NotFound:
        print(f"Error: The file '{file_name}' was not found in bucket '{GCS_BUCKET_NAME}'.")
        return []
    except Exception as e:
        print(f"An unexpected error occurred while reading '{file_name}' from GCS: {e}")
        return []
