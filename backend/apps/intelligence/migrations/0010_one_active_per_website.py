from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("intelligence", "0009_attach_existing_work_to_a_website")]

    operations = [
        migrations.AddConstraint(
            model_name="companyprofile",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("organization",),
                name="one_active_profile_per_organization",
            ),
        ),
        migrations.AddConstraint(
            model_name="icp",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("organization", "profile"),
                name="one_active_icp_per_profile",
            ),
        ),
        migrations.AddConstraint(
            model_name="marketrecommendation",
            constraint=models.UniqueConstraint(
                fields=("organization", "profile", "country"),
                name="one_recommendation_per_country_per_profile",
            ),
        ),
    ]
