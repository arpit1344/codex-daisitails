import json
from xml.etree import ElementTree as XML


def video_metadata(video, watch_url, playback_url, thumbnail_url):
    if not thumbnail_url:
        return None
    data = {
        '@context': 'https://schema.org', '@type': 'VideoObject',
        'name': video.title, 'description': video.description or video.meta_description,
        'thumbnailUrl': [thumbnail_url], 'uploadDate': video.created_at.isoformat(),
        'url': watch_url, 'contentUrl': playback_url, 'inLanguage': video.language,
    }
    if video.duration_seconds:
        data['duration'] = f'PT{video.duration_seconds}S'
    return data


def structured_video(data):
    return json.dumps(data, ensure_ascii=False).replace('<', '\\u003c') if data else ''


def write_search_files(output, public_origin, entries):
    sitemap = XML.Element('urlset', {
        'xmlns': 'http://www.sitemaps.org/schemas/sitemap/0.9',
        'xmlns:video': 'http://www.google.com/schemas/sitemap-video/1.1',
    })
    XML.SubElement(XML.SubElement(sitemap, 'url'), 'loc').text = public_origin + '/videos/'
    for watch_url, metadata in entries:
        page = XML.SubElement(sitemap, 'url')
        XML.SubElement(page, 'loc').text = watch_url
        if metadata:
            video = XML.SubElement(page, 'video:video')
            for tag, value in {
                'thumbnail_loc': metadata['thumbnailUrl'][0], 'title': metadata['name'],
                'description': metadata['description'][:2048], 'content_loc': metadata['contentUrl'],
            }.items():
                XML.SubElement(video, f'video:{tag}').text = value
    XML.ElementTree(sitemap).write(output / 'sitemap.xml', encoding='utf-8', xml_declaration=True)
    (output / 'robots.txt').write_text(
        f'User-agent: *\nAllow: /\nSitemap: {public_origin}/sitemap.xml\n', encoding='utf-8',
    )
