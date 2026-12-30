from django.db import migrations


PERMISSIONS = (
    ('shop', 'review', 'view_review', 'Can view review'),
    ('shop', 'review', 'change_review', 'Can change review'),
    ('auth', 'user', 'view_user', 'Can view user'),
)


def extend_manager_group(apps, schema_editor):
    """Give an existing Manager group its new permissions.

    A new database has no groups yet; the post_migrate signal creates them
    with these permissions already included.
    """
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    manager = Group.objects.filter(name='Manager').first()
    if manager is None:
        return

    for app_label, model, codename, name in PERMISSIONS:
        content_type, _ = ContentType.objects.get_or_create(app_label=app_label, model=model)
        permission, _ = Permission.objects.get_or_create(
            content_type=content_type,
            codename=codename,
            defaults={'name': name},
        )
        manager.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('shop', '0019_pendingregistration'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.RunPython(extend_manager_group, migrations.RunPython.noop),
    ]
