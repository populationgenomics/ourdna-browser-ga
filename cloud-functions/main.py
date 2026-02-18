import os
import functions_framework
import logging
import google.api_core.exceptions
from google.cloud import bigquery

PROJECT_ID = os.getenv('BQ_PROJECT_ID')
DATASET_NAME = os.getenv('BQ_DATASET_NAME')
TABLE_NAME = os.getenv('BQ_LOGS_TABLE_NAME')

TABLE_ID = f'{PROJECT_ID}.{DATASET_NAME}.{TABLE_NAME}'

logger = logging.getLogger(__name__)

@functions_framework.cloud_event
def export_usage_logs(cloud_event):
    data = cloud_event.data

    event_id = cloud_event['id']
    event_source = cloud_event['source']
    event_type = cloud_event['type']

    if event_type != 'google.cloud.storage.object.v1.finalized':
        return

    file_name = data['name']
    bucket_name = data['bucket']

    if 'usage' not in file_name:
        return

    print(f'Event id: {event_id}\nEvent source: {event_source}')
    
    client = bigquery.Client(project=PROJECT_ID)
    
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.CSV,
        skip_leading_rows=1,
        autodetect=False, # Table schema is already setup
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
    )
    
    uri = f'gs://{bucket_name}/{file_name}'

    print(f'Importing {uri} to BQ table {TABLE_ID}')

    try:
        load_job = client.load_table_from_uri(uri, TABLE_ID, job_config=job_config)
        load_job.result() # Wait for completion
    except google.api_core.exceptions.Forbidden as e:
        logger.error(f'Permission denied when loading {uri}: {e}')
        return
    except Exception as e:
        logger.error(f'Failed to load {uri}: {e}')
        return