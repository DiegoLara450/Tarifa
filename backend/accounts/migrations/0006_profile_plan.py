from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_payout_and_payments"),
    ]

    operations = [
        migrations.AddField(
            model_name="profile",
            name="plan",
            field=models.CharField(
                choices=[("free", "Gratis"), ("pass", "Pase"), ("pro", "Pro mensual")],
                default="free",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="profile",
            name="plan_active_until",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
