from django.db import migrations


def attach_existing_work_to_the_one_website(apps, schema_editor):
    """Until now a workspace had exactly one company profile, so everything it
    had saved belongs to that one. Mark it active and point its ICPs and
    market rankings at it; otherwise they would belong to no website and
    vanish from every screen that now filters by one."""
    CompanyProfile = apps.get_model("intelligence", "CompanyProfile")
    ICP = apps.get_model("intelligence", "ICP")
    MarketRecommendation = apps.get_model("intelligence", "MarketRecommendation")

    for profile in CompanyProfile.objects.all():
        profile.is_active = True
        profile.save(update_fields=["is_active"])
        ICP.objects.filter(organization_id=profile.organization_id, profile=None).update(
            profile=profile
        )
        MarketRecommendation.objects.filter(
            organization_id=profile.organization_id, profile=None
        ).update(profile=profile)


class Migration(migrations.Migration):
    # Its own migration: Postgres refuses to alter a table in the same
    # transaction that has queued foreign-key checks against it.
    dependencies = [("intelligence", "0008_several_websites_per_workspace")]

    operations = [
        migrations.RunPython(attach_existing_work_to_the_one_website, migrations.RunPython.noop),
    ]
