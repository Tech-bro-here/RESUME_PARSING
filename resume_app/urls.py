from django.urls import path
from resume_app import views

urlpatterns = [
    path('',              views.dashboard,        name='dashboard'),
    path('trigger/',      views.trigger_pipeline, name='trigger_pipeline'),
    path('progress/',     views.pipeline_progress,name='pipeline_progress'),
    path('export/csv/',   views.export_csv,       name='export_csv'),
    path('sync-sheets/',  views.sync_sheets_only, name='sync_sheets_only'),
    path('health/',       views.health_check,     name='health_check'),
    path('reset-all/',    views.reset_all,        name='reset_all'),
    path('candidate/<int:pk>/', views.candidate_detail, name='candidate_detail'),
]