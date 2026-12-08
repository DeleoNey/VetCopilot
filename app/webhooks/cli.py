from app.core.config import settings
from app.webhooks.tables import ensure_tables, make_client


def main() -> None:
    client = make_client(settings.aws_region, settings.dynamodb_endpoint)
    created = ensure_tables(
        client, settings.webhook_events_table, settings.webhook_deliveries_table
    )
    print(f"created={created or 'nothing (tables already exist)'}")


if __name__ == "__main__":
    main()
