# Exporting GA and downloads data to BQ

Enable usage logs for the relevant project. You will need to know the bucket that the logs appear in.

> [!NOTE]
> Ensure the `$USAGE_LOGS_BUCKET` variable is set to the raw bucket name *without* the `gs://` prefix (e.g., `usage-logs-test-bucket`, not `gs://usage-logs-test-bucket`).
> Eventarc requires the bucket name strictly in this format.

Fill in the `.env` file with the required project and resource names.

---

### Step 1: Set up the BigQuery Tables

First, create a dataset in your target BigQuery project.
```shell
bq --project_id=$BQ_PROJECT_ID mk --dataset $BQ_PROJECT_ID:$BQ_DATASET_NAME
```

Next, create the destination table with the correct schema for the usage logs.
```shell
bq --project_id=$BQ_PROJECT_ID mk \
  --table \
  --schema 'time_micros:INTEGER,c_ip:STRING,c_ip_type:INTEGER,c_ip_region:STRING,cs_method:STRING,cs_uri:STRING,sc_status:INTEGER,cs_bytes:INTEGER,sc_bytes:INTEGER,time_taken_micros:INTEGER,cs_host:STRING,cs_referer:STRING,cs_user_agent:STRING,s_request_id:STRING,cs_operation:STRING,cs_bucket:STRING,cs_object:STRING' \
  $BQ_DATASET_NAME.$BQ_LOGS_TABLE_NAME
```

---

### Step 2: Configure Service Accounts and IAM Permissions

This section sets up all the identities and permissions required for the Cloud Run service, the Eventarc trigger, and the underlying Google Cloud services to communicate securely.

#### A. Runtime Identity (`bq-export-runtime`)

This service account is the identity the Cloud Run service assumes while executing.

1.  **Create the service account:**
    ```shell
    gcloud iam service-accounts create bq-export-runtime \
      --project=$LOGS_PROJECT_ID \
      --display-name="BQ Export Runtime Service Account"
    ```

2.  **Grant permission to write to BigQuery:** This allows the function to insert data into the target table in the separate BigQuery project.
    ```shell
    gcloud projects add-iam-policy-binding $BQ_PROJECT_ID \
      --member="serviceAccount:bq-export-runtime@$LOGS_PROJECT_ID.iam.gserviceaccount.com" \
      --role="roles/bigquery.dataEditor"
    ```

3. **Grant permission to run BigQuery jobs:** This enables the function to run the jobs that will insert data into the BigQuery table.
    ```shell
    gcloud projects add-iam-policy-binding $BQ_PROJECT_ID \
      --member="serviceAccount:bq-export-runtime@$LOGS_PROJECT_ID.iam.gserviceaccount.com" \
      --role="roles/bigquery.jobUser"
    ```

4. **Allow the Cloud Run runtime service account to read the log files from the bucket:**
    ```shell
    gcloud storage buckets add-iam-policy-binding gs://$USAGE_LOGS_BUCKET \
      --member="serviceAccount:bq-export-runtime@$LOGS_PROJECT_ID.iam.gserviceaccount.com" \
      --role="roles/storage.objectViewer"
    ```

#### B. Invoker Identity (`bq-export-invoker`)

This service account is the identity Eventarc uses to securely trigger the private Cloud Run service.

1.  **Create the service account:**
    ```shell
    gcloud iam service-accounts create bq-export-invoker \
      --project=$LOGS_PROJECT_ID \
      --display-name="Invokes the export-to-bq Cloud Function via Eventarc"
    ```

2.  **Allow the invoker to be discovered by Eventarc:** This role is necessary for Eventarc to manage events for this identity.
    ```shell
    gcloud projects add-iam-policy-binding $LOGS_PROJECT_ID \
      --member="serviceAccount:bq-export-invoker@$LOGS_PROJECT_ID.iam.gserviceaccount.com" \
      --role="roles/eventarc.eventReceiver"
    ```

#### C. Google-Managed Service Agents

These commands grant permissions to Google's own service agents, which perform actions on your behalf.

1.  **Allow Cloud Storage to publish Pub/Sub events:** When a new log file is created, this permission lets the Cloud Storage service agent publish a notification message for Eventarc.
    ```shell
    PROJECT_NUMBER=$(gcloud projects describe $LOGS_PROJECT_ID --format="value(projectNumber)")
    gcloud projects add-iam-policy-binding $LOGS_PROJECT_ID \
      --member="serviceAccount:service-${PROJECT_NUMBER}@gs-project-accounts.iam.gserviceaccount.com" \
      --role="roles/pubsub.publisher"
    ```

2.  **Grant the Eventarc Service Agent its default role:** While often applied automatically, explicitly granting this ensures the Eventarc agent can manage underlying resources like Pub/Sub subscriptions.
    ```shell
    gcloud projects add-iam-policy-binding $LOGS_PROJECT_ID \
       --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-eventarc.iam.gserviceaccount.com" \
       --role="roles/eventarc.serviceAgent"
    ```

3.  **Allow the Pub/Sub Service Agent to create auth tokens:** For Eventarc to invoke a private Cloud Run service, it uses a Pub/Sub push subscription. This permission allows the Pub/Sub agent to create an OIDC identity token for the `bq-export-invoker` service account, which is then used to authenticate to Cloud Run.
    ```shell
    gcloud projects add-iam-policy-binding $LOGS_PROJECT_ID \
      --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com" \
      --role="roles/iam.serviceAccountTokenCreator"
    ```

4. **Allow the Eventarc Service Agent to validate the existence of the usage logs bucket:**
    ```shell
    PROJECT_NUMBER=$(gcloud projects describe $LOGS_PROJECT_ID --format="value(projectNumber)")
    gcloud storage buckets add-iam-policy-binding gs://$USAGE_LOGS_BUCKET \
      --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-eventarc.iam.gserviceaccount.com" \
      --role="roles/storage.bucketViewer"
    ```

5. **Grant the BigQuery Service Agent access to the usage logs bucket:**
    ```shell
    PROJECT_NUMBER=$(gcloud projects describe $LOGS_PROJECT_ID --format="value(projectNumber)")
    gcloud storage buckets add-iam-policy-binding gs://$USAGE_LOGS_BUCKET \
      --member="serviceAccount:ga-${PROJECT_NUMBER}@bigquery-encryption.iam.gserviceaccount.com" \
      --role="roles/storage.objectViewer"
    ```

---

### Step 3: Deploy Resources

With all permissions configured, you can now deploy the Cloud Run service and the Eventarc trigger.

1.  **Deploy the Cloud Run service:** This command packages and deploys the function source code. The service is deployed as `--no-allow-unauthenticated`, meaning it requires IAM-based authentication to be invoked.
    ```shell
    gcloud run deploy export-to-bq \
      --project $LOGS_PROJECT_ID \
      --source ./cloud-functions/ \
      --function export_usage_logs \
      --region australia-southeast1 \
      --service-account bq-export-runtime@$LOGS_PROJECT_ID.iam.gserviceaccount.com \
      --no-allow-unauthenticated \
      --set-env-vars BQ_PROJECT_ID=$BQ_PROJECT_ID \
      --set-env-vars BQ_DATASET_NAME=$BQ_DATASET_NAME \
      --set-env-vars BQ_LOGS_TABLE_NAME=$BQ_LOGS_TABLE_NAME
    ```

2.  **Grant the invoker service account permission to call the new service:** Now that the service exists, bind the `bq-export-invoker` service account to it with the `run.invoker` role.
    ```shell
    gcloud run services add-iam-policy-binding export-to-bq \
      --region=australia-southeast1 \
      --member=serviceAccount:bq-export-invoker@$LOGS_PROJECT_ID.iam.gserviceaccount.com \
      --role="roles/run.invoker" \
      --project=$LOGS_PROJECT_ID
    ```

3.  **Create the Eventarc trigger:** This final step connects the Cloud Storage bucket event (`object.finalized`) to the Cloud Run service, using the `bq-export-invoker` account as the authenticated intermediary.
    ```shell
    gcloud eventarc triggers create logs-updated \
      --location=australia-southeast1 \
      --destination-run-service=export-to-bq \
      --destination-run-region=australia-southeast1 \
      --project=$LOGS_PROJECT_ID \
      --event-filters="type=google.cloud.storage.object.v1.finalized" \
      --event-filters="bucket=$USAGE_LOGS_BUCKET" \
      --service-account=bq-export-invoker@$LOGS_PROJECT_ID.iam.gserviceaccount.com
    ```
