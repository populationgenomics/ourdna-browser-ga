Enable usage logs for the relevant project. You will need to know the bucket that the logs appear in.
Fill in the `.env` file.

# Set up the BQ tables
First, create a dataset in your target BigQuery project:
```
bq --project_id=$BQ_PROJECT_ID mk --dataset $BQ_PROJECT_ID:$BQ_DATASET_NAME
```

Create a table with the appropriate schema matching your CSV headers:
```shell
bq --project_id=$BQ_PROJECT_ID mk \
  --table \
  --schema 'time_micros:INTEGER,c_ip:STRING,c_ip_type:INTEGER,c_ip_region:STRING,cs_method:STRING,cs_uri:STRING,sc_status:INTEGER,cs_bytes:INTEGER,sc_bytes:INTEGER,time_taken_micros:INTEGER,cs_host:STRING,cs_referer:STRING,cs_user_agent:STRING,s_request_id:STRING,cs_operation:STRING,cs_bucket:STRING,cs_object:STRING' \
  $BQ_DATASET_NAME.$BQ_LOGS_TABLE_NAME
```

# Set up the cloud function
Create a service account to invoke the cloud function:
```
gcloud iam service-accounts create bq-export-invoker --project=$LOGS_PROJECT_ID
```

Create the cloud function:
```
gcloud run deploy export-to-bq \
  --project $LOGS_PROJECT_ID \
  --source ./cloud-functions/ \
  --function export_usage_logs \
  --base-image python311 \
  --region australia-southeast1 \
  --no-allow-unauthenticated \
  --set-env-vars BQ_PROJECT_ID=$BQ_PROJECT_ID \
  --set-env-vars BQ_DATASET_NAME=$BQ_DATASET_NAME \
  --set-env-vars BQ_LOGS_TABLE_NAME=$BQ_LOGS_TABLE_NAME
```
Select yes when prompted to create an Artifact Registry Docker repo.

Give the service account you created earlier permission to trigger the cloud function:
```shell
gcloud run services add-iam-policy-binding export-to-bq \
  --region=australia-southeast1 \
  --member=serviceAccount:bq-export-invoker@$LOGS_PROJECT_ID.iam.gserviceaccount.com \
  --role="roles/run.invoker" --project=$LOGS_PROJECT_ID
```

Create an EventArc trigger:
```
gcloud eventarc triggers create logs-updated \
  --location=australia-southeast1 \
  --destination-run-service=export_to_bq \
  --destination-run-region=australia-southeast1 \
  --project=$LOGS_PROJECT_ID \
  --event-filters="type=google.cloud.storage.object.v1.finalized" \
  --event-filters="bucket=$USAGE_LOGS_BUCKET" \
  --service-account=bq-export-invoker@$LOGS_PROJECT_ID.iam.gserviceaccount.com
```
