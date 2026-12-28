"""Overall status outcomes for GET /health/.

The endpoint checks three services: database, S3, and RabbitMQ.
All three healthy is ``healthy`` with HTTP 200. A mix is ``degraded``
with HTTP 200. None healthy is ``unhealthy`` with HTTP 503.
"""

from unittest.mock import patch

from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

HEALTH_URL = "/health/"

PROBE_SETTINGS = {
    "AWS_ACCESS_KEY_ID": "test-access-key",
    "AWS_SECRET_ACCESS_KEY": "test-secret-key",
    "AWS_STORAGE_BUCKET_NAME": "test-bucket-nq",
    "AWS_S3_ENDPOINT_URL": "https://s3.example.test",
    "CELERY_BROKER_URL": "amqp://guest:guest@localhost:5672//",
}


@override_settings(**PROBE_SETTINGS)
class HealthCheckStatusTests(APITestCase):
    @patch("core.views.pika.BlockingConnection")
    @patch("core.views.boto3.client")
    @patch("core.views.connection.cursor")
    def test_healthy_when_all_three_services_are_healthy(
        self, mock_cursor, mock_boto_client, mock_blocking
    ):
        mock_cursor.return_value.__enter__.return_value.fetchone.return_value = (1,)
        mock_boto_client.return_value.list_objects_v2.return_value = {}
        mock_blocking.return_value.close.return_value = None

        response = self.client.get(HEALTH_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "healthy")

    @patch("core.views.pika.BlockingConnection")
    @patch("core.views.boto3.client")
    @patch("core.views.connection.cursor")
    def test_degraded_when_only_some_services_are_healthy(
        self, mock_cursor, mock_boto_client, mock_blocking
    ):
        mock_cursor.return_value.__enter__.return_value.fetchone.return_value = (1,)
        mock_boto_client.return_value.list_objects_v2.side_effect = Exception(
            "S3 unavailable"
        )
        mock_blocking.return_value.close.return_value = None

        response = self.client.get(HEALTH_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "degraded")

    @patch("core.views.pika.BlockingConnection")
    @patch("core.views.boto3.client")
    @patch("core.views.connection.cursor")
    def test_unhealthy_when_none_of_the_services_are_healthy(
        self, mock_cursor, mock_boto_client, mock_blocking
    ):
        mock_cursor.side_effect = Exception("database unavailable")
        mock_boto_client.return_value.list_objects_v2.side_effect = Exception(
            "S3 unavailable"
        )
        mock_blocking.side_effect = Exception("RabbitMQ unavailable")

        response = self.client.get(HEALTH_URL)

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data["status"], "unhealthy")
