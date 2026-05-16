from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name='Candidate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(blank=True, max_length=255)),
                ('email', models.EmailField(blank=True, max_length=254)),
                ('phone', models.CharField(blank=True, max_length=50)),
                ('location', models.CharField(blank=True, max_length=255)),
                ('qualification', models.CharField(blank=True, max_length=255)),
                ('year_of_passout', models.CharField(blank=True, max_length=10)),
                ('internship_start_date', models.CharField(blank=True, max_length=50)),
                ('internship_end_date', models.CharField(blank=True, max_length=50)),
                ('internship_topic', models.CharField(blank=True, max_length=500)),
                ('work_experience', models.TextField(blank=True)),
                ('resume_file', models.FileField(blank=True, upload_to='resumes/')),
                ('source_email', models.EmailField(blank=True, help_text='Email from which resume was received', max_length=254)),
                ('gmail_message_id', models.CharField(blank=True, max_length=255, null=True, unique=True)),
                ('extracted_at', models.DateTimeField(auto_now_add=True)),
                ('synced_to_sheet', models.BooleanField(default=False)),
                ('raw_text', models.TextField(blank=True, help_text='Raw text extracted from resume')),
            ],
            options={
                'verbose_name': 'Candidate',
                'verbose_name_plural': 'Candidates',
                'ordering': ['-extracted_at'],
            },
        ),
    ]
