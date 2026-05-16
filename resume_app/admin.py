from django.contrib import admin
from resume_app.models import Candidate


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = [
        'name', 'email', 'phone', 'location',
        'qualification', 'year_of_passout',
        'internship_topic', 'synced_to_sheet', 'extracted_at'
    ]
    list_filter = ['synced_to_sheet', 'extracted_at']
    search_fields = ['name', 'email', 'phone', 'location', 'internship_topic']
    readonly_fields = ['extracted_at', 'raw_text', 'gmail_message_id']
    ordering = ['-extracted_at']

    fieldsets = (
        ('Identity', {
            'fields': ('name', 'email', 'phone', 'location')
        }),
        ('Education', {
            'fields': ('qualification', 'year_of_passout')
        }),
        ('Internship', {
            'fields': ('internship_start_date', 'internship_end_date', 'internship_topic')
        }),
        ('Experience', {
            'fields': ('work_experience',)
        }),
        ('Meta', {
            'fields': ('resume_file', 'source_email', 'gmail_message_id',
                       'synced_to_sheet', 'extracted_at'),
            'classes': ('collapse',)
        }),
        ('Raw Data', {
            'fields': ('raw_text',),
            'classes': ('collapse',)
        }),
    )
