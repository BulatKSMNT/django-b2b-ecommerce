from django.db import migrations


class Migration(migrations.Migration):
    # The Django session key is a credential; it must not be stored in analytics data
    # or shown in the admin.
    dependencies = [("tracking", "0001_initial")]

    operations = [
        migrations.RemoveField(model_name="visitor", name="session_key"),
    ]
