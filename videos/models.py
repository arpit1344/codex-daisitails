import io
import re
import uuid
from pathlib import Path

from PIL import Image, ImageOps
from django.core.files.base import ContentFile
from django.core.validators import FileExtensionValidator, MaxValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    class Meta:
        ordering = ['name']
        verbose_name_plural = 'categories'
    def __str__(self):
        return self.name

class Tag(models.Model):
    name = models.CharField(max_length=60, unique=True)

    def __str__(self):
        return self.name


class Video(models.Model):
    tags = models.ManyToManyField(Tag, blank=True, related_name='videos')
    LANGUAGE_CHOICES = [
        ('Hindi', 'Hindi'), ('English', 'English'), ('Bengali', 'Bengali'),
        ('Punjabi', 'Punjabi'), ('Tamil', 'Tamil'), ('Telugu', 'Telugu'),
        ('Other', 'Other'),
    ]
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True, max_length=220)
    description = models.TextField(blank=True)
    seo_title = models.CharField(max_length=60, blank=True, help_text='Optional search result title. Leave blank to use the video title.')
    seo_description = models.CharField(max_length=160, blank=True, help_text='Optional search result description. Leave blank to use the video description.')
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name='videos')
    file = models.FileField(upload_to='videos/%Y/%m/', validators=[FileExtensionValidator(['mp4', 'webm', 'ogv'])], help_text='Upload MP4, WebM or OGV. MP4 with H.264/AAC is recommended.')
    thumbnail = models.ImageField(upload_to='thumbnails/%Y/%m/', blank=True)
    preview = models.FileField(upload_to='previews/%Y/%m/', blank=True)
    duration = models.CharField(max_length=12, blank=True, help_text='Display duration, e.g. 12:30')
    duration_seconds = models.PositiveIntegerField(default=0, help_text='Used for duration filters. It is filled automatically from the display duration.')
    language = models.CharField(max_length=20, choices=LANGUAGE_CHOICES, default='Hindi', db_index=True)
    quality = models.CharField(max_length=8, choices=[('', 'Not specified'), ('HD', 'HD'), ('2K', '2K'), ('4K', '4K')], blank=True)
    editor_rating = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)], help_text='Editorial score from 0 to 100, not a user vote.')
    views = models.PositiveBigIntegerField(default=0, editable=False)
    is_published = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-created_at', '-pk']
    def __str__(self):
        return self.title
    def get_absolute_url(self):
        return reverse('video_detail', args=[self.slug])

    @property
    def meta_title(self):
        return self.seo_title or self.title

    @property
    def meta_description(self):
        text = self.seo_description or self.description or f'Watch {self.title} on Video Tales.'
        return text[:160]

    @staticmethod
    def parse_duration(value):
        if not value or not re.fullmatch(r'\d{1,3}:[0-5]\d(?::[0-5]\d)?', value.strip()):
            return 0
        parts = [int(part) for part in value.split(':')]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        return parts[0] * 3600 + parts[1] * 60 + parts[2]

    def save(self, *args, **kwargs):
        self.duration_seconds = self.parse_duration(self.duration)
        if self.thumbnail and not self.thumbnail._committed:
            image = ImageOps.exif_transpose(Image.open(self.thumbnail))
            image.thumbnail((1280, 720), Image.Resampling.LANCZOS)
            if image.mode not in ('RGB', 'RGBA'):
                image = image.convert('RGB')
            output = io.BytesIO()
            image.save(output, format='WEBP', quality=78, method=6)
            name = f'{Path(self.thumbnail.name).stem}.webp'
            self.thumbnail = ContentFile(output.getvalue(), name=name)
        super().save(*args, **kwargs)


class VideoImport(models.Model):
    source_url = models.URLField(max_length=2000, help_text='Direct HTTPS MP4, WebM or OGV link from an allowed source domain.')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL)
    tags = models.ManyToManyField(Tag, blank=True)
    thumbnail = models.ImageField(upload_to='import-thumbnails/', blank=True)
    rights_confirmed = models.BooleanField(help_text='I own or license this non-explicit video and have permission to import it.')
    status = models.CharField(max_length=12, default='queued', choices=[('queued', 'Queued'), ('processing', 'Processing'), ('ready', 'Ready for review'), ('failed', 'Failed')], db_index=True)
    error = models.CharField(max_length=300, blank=True)
    video = models.OneToOneField(Video, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.title


class TelegramVideoJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    update_id = models.BigIntegerField(unique=True)
    owner_id = models.CharField(max_length=30)
    file_id = models.CharField(max_length=512)
    filename = models.CharField(max_length=255)
    file_size = models.PositiveBigIntegerField()
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    duration = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=12, default='queued', db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    video = models.OneToOneField(Video, null=True, blank=True, on_delete=models.SET_NULL)
    error = models.CharField(max_length=200, blank=True)
    destination_chat_id = models.CharField(max_length=40, blank=True)
    owner_delivered = models.BooleanField(default=False)
    channel_delivered = models.BooleanField(default=False)
    acknowledgement_message_id = models.BigIntegerField(null=True, blank=True)
    owner_message_id = models.BigIntegerField(null=True, blank=True)
    channel_message_id = models.BigIntegerField(null=True, blank=True)


class TelegramDestination(models.Model):
    owner_id = models.CharField(max_length=30, primary_key=True)
    chat_id = models.CharField(max_length=40, blank=True)
    title = models.CharField(max_length=255, blank=True)
    awaiting_forward = models.BooleanField(default=False)


class HubLink(models.Model):
    title = models.CharField(max_length=120)
    url = models.URLField(max_length=2000)
    description = models.CharField(max_length=240, blank=True)
    image = models.ImageField(upload_to='link-hub/%Y/%m/', blank=True)
    position = models.PositiveIntegerField(default=10)
    is_active = models.BooleanField(default=True)
    source_update_id = models.BigIntegerField(null=True, blank=True, unique=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'pk']

    def __str__(self):
        return self.title


class HubProfile(models.Model):
    title = models.CharField(max_length=80, default='Video Tales')
    bio = models.CharField(max_length=240, default='All my links, in one place.')
    image = models.ImageField(upload_to='link-hub/profile/', blank=True)
    ads_enabled = models.BooleanField(default=True)
    pending_photo_link = models.ForeignKey(HubLink, null=True, blank=True, on_delete=models.SET_NULL)
    pending_profile_photo = models.BooleanField(default=False)


class BotMenuState(models.Model):
    owner_id = models.CharField(max_length=30, primary_key=True)
    action = models.CharField(max_length=40)
    data = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)


class ForwardSchedule(models.Model):
    owner_id = models.CharField(max_length=30, primary_key=True)
    channel_id = models.CharField(max_length=40, blank=True)
    channel_title = models.CharField(max_length=255, blank=True)
    interval_minutes = models.PositiveIntegerField(default=60)
    paused = models.BooleanField(default=True)
    next_due = models.DateTimeField(default=timezone.now)
    pending_action = models.CharField(max_length=30, blank=True)


class ForwardPost(models.Model):
    owner = models.ForeignKey(ForwardSchedule, on_delete=models.CASCADE)
    source_message_id = models.BigIntegerField()
    fingerprint = models.CharField(max_length=64)
    summary = models.CharField(max_length=160)
    status = models.CharField(max_length=16, default='queued', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    destination_id = models.CharField(max_length=40, blank=True)
    sent_message_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['pk']
        constraints = [models.UniqueConstraint(fields=['owner', 'source_message_id'], name='forward_source_once')]
