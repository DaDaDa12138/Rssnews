//! Bounded, pure RSS/Atom parser for NewsBlur.
//!
//! The library never performs network, DNS, database, Redis or filesystem
//! access. It accepts bytes that the Python fetcher already downloaded and
//! returns a small, typed JSON document that the Python adapter can turn into
//! a feedparser-compatible object.

use feed_rs::model::{Entry, Feed, Link, MediaObject, Text};
use flate2::read::GzDecoder;
use serde::Serialize;
use std::io::Read;

pub const SCHEMA: &str = "newsblur.feed_core.v1";
pub const DEFAULT_MAX_INPUT_BYTES: usize = 8 * 1024 * 1024;
pub const DEFAULT_MAX_OUTPUT_BYTES: usize = 8 * 1024 * 1024;
pub const DEFAULT_MAX_ENTRIES: usize = 500;
pub const DEFAULT_MAX_DEPTH: usize = 64;
pub const DEFAULT_TIMEOUT_MS: u64 = 2_000;

#[derive(Debug, Clone)]
pub struct Limits {
    pub max_input_bytes: usize,
    pub max_output_bytes: usize,
    pub max_entries: usize,
    pub max_depth: usize,
    pub timeout_ms: u64,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            max_input_bytes: DEFAULT_MAX_INPUT_BYTES,
            max_output_bytes: DEFAULT_MAX_OUTPUT_BYTES,
            max_entries: DEFAULT_MAX_ENTRIES,
            max_depth: DEFAULT_MAX_DEPTH,
            timeout_ms: DEFAULT_TIMEOUT_MS,
        }
    }
}

#[derive(Debug, Serialize)]
pub struct ParseError {
    pub code: &'static str,
    pub message: String,
}

#[derive(Debug, Serialize)]
pub struct Stats {
    pub input_bytes: usize,
    pub decompressed_bytes: usize,
    pub entries: usize,
    pub entries_truncated: bool,
    pub max_depth: usize,
}

#[derive(Debug, Serialize)]
pub struct Success {
    pub schema: &'static str,
    pub ok: bool,
    pub feed_type: String,
    pub feed: CompatFeed,
    pub stats: Stats,
}

#[derive(Debug, Serialize)]
pub struct Failure {
    pub schema: &'static str,
    pub ok: bool,
    pub error: ParseError,
}

#[derive(Debug, Serialize, Default)]
pub struct CompatFeed {
    pub version: String,
    pub title: Option<String>,
    pub link: Option<String>,
    pub description: Option<String>,
    pub icon: Option<String>,
    pub logo: Option<String>,
    pub links: Vec<CompatLink>,
    pub entries: Vec<CompatEntry>,
}

#[derive(Debug, Serialize, Default)]
pub struct CompatLink {
    pub rel: Option<String>,
    #[serde(rename = "type")]
    pub media_type: Option<String>,
    pub href: String,
    pub title: Option<String>,
}

#[derive(Debug, Serialize, Default)]
pub struct CompatEntry {
    pub id: String,
    pub guid: String,
    pub link: Option<String>,
    pub links: Vec<CompatLink>,
    pub title: String,
    pub summary: Option<String>,
    pub summary_detail: Option<CompatText>,
    pub content: Vec<CompatText>,
    pub published: Option<String>,
    pub updated: Option<String>,
    pub author: Option<String>,
    pub authors: Vec<CompatPerson>,
    pub credit: Option<String>,
    pub media_content: Vec<CompatMedia>,
}

#[derive(Debug, Serialize, Default)]
pub struct CompatText {
    #[serde(rename = "type")]
    pub media_type: String,
    pub value: String,
}

#[derive(Debug, Serialize, Default)]
pub struct CompatPerson {
    pub name: Option<String>,
    pub email: Option<String>,
    pub uri: Option<String>,
}

#[derive(Debug, Serialize, Default)]
pub struct CompatMedia {
    pub url: String,
    #[serde(rename = "type")]
    pub media_type: Option<String>,
    pub medium: Option<String>,
}

/// Parse one already-fetched feed document. Returns a typed JSON string.
pub fn parse_to_json(raw: &[u8], limits: &Limits) -> Result<String, ParseError> {
    let result = parse(raw, limits)?;
    serde_json::to_string(&result).map_err(|e| ParseError {
        code: "serialize_error",
        message: e.to_string(),
    })
}

/// Parse bytes with explicit bounds. JSON Feed is intentionally rejected here:
/// the Python JSON path remains the single implementation for JSON feeds.
pub fn parse(raw: &[u8], limits: &Limits) -> Result<Success, ParseError> {
    if raw.is_empty() {
        return Err(err("empty_input", "feed body is empty"));
    }
    if raw.len() > limits.max_input_bytes {
        return Err(err("input_too_large", "feed body exceeds the input limit"));
    }
    let (bytes, decompressed_bytes) = maybe_gunzip(raw, limits)?;
    if is_json(&bytes) {
        return Err(err(
            "unsupported_json",
            "JSON feeds stay on the Python parser path",
        ));
    }
    if contains_doctype_or_entity(&bytes) {
        return Err(err(
            "unsupported_doctype",
            "DOCTYPE and ENTITY declarations are rejected",
        ));
    }
    let max_depth = xml_depth(&bytes)?;
    if max_depth > limits.max_depth {
        return Err(err(
            "depth_exceeded",
            "XML nesting exceeds the configured depth limit",
        ));
    }
    let feed = feed_rs::parser::parse(&bytes[..]).map_err(|e| ParseError {
        code: "parse_error",
        message: e.to_string(),
    })?;
    let feed_type = format!("{:?}", feed.feed_type).to_lowercase();
    let mut compat = map_feed(&feed, limits.max_entries);
    let entries = compat.entries.len();
    let entries_truncated = feed.entries.len() > limits.max_entries;
    compat.version = feed_type.clone();
    Ok(Success {
        schema: SCHEMA,
        ok: true,
        feed_type,
        feed: compat,
        stats: Stats {
            input_bytes: raw.len(),
            decompressed_bytes,
            entries,
            entries_truncated,
            max_depth,
        },
    })
}

pub fn error_json(error: &ParseError) -> String {
    serde_json::to_string(&Failure {
        schema: SCHEMA,
        ok: false,
        error: ParseError {
            code: error.code,
            message: error.message.clone(),
        },
    })
    .unwrap_or_else(|_| {
        "{\"schema\":\"newsblur.feed_core.v1\",\"ok\":false,\"error\":{\"code\":\"serialize_error\",\"message\":\"could not serialize error\"}}".to_string()
    })
}

fn err(code: &'static str, message: &str) -> ParseError {
    ParseError {
        code,
        message: message.to_string(),
    }
}

fn maybe_gunzip(raw: &[u8], limits: &Limits) -> Result<(Vec<u8>, usize), ParseError> {
    if raw.len() < 2 || raw[0] != 0x1f || raw[1] != 0x8b {
        return Ok((raw.to_vec(), raw.len()));
    }
    let mut decoder = GzDecoder::new(raw);
    let mut out = Vec::new();
    let limit = limits.max_input_bytes as u64 + 1;
    decoder
        .by_ref()
        .take(limit)
        .read_to_end(&mut out)
        .map_err(|e| err("gzip_error", &e.to_string()))?;
    if out.len() > limits.max_input_bytes {
        return Err(err(
            "decompressed_too_large",
            "decompressed feed exceeds the input limit",
        ));
    }
    Ok((out.clone(), out.len()))
}

fn is_json(bytes: &[u8]) -> bool {
    let text = String::from_utf8_lossy(bytes);
    text.trim_start_matches(['\u{feff}', ' ', '\t', '\r', '\n'])
        .starts_with('{')
}

fn contains_doctype_or_entity(bytes: &[u8]) -> bool {
    let text = String::from_utf8_lossy(bytes).to_ascii_lowercase();
    text.contains("<!doctype") || text.contains("<!entity")
}

/// A small XML nesting scanner. It skips comments, CDATA, processing
/// instructions and declarations so HTML inside CDATA is not mistaken for XML
/// depth. It is deliberately conservative: malformed markup still gets a
/// normal parser error after this check.
fn xml_depth(bytes: &[u8]) -> Result<usize, ParseError> {
    let text = String::from_utf8_lossy(bytes);
    let chars: Vec<char> = text.chars().collect();
    let mut i = 0usize;
    let mut depth: usize = 0;
    let mut max_depth: usize = 0;
    while i < chars.len() {
        if chars[i] != '<' {
            i += 1;
            continue;
        }
        i += 1;
        if i >= chars.len() {
            break;
        }
        match chars[i] {
            '!' => {
                i += 1;
                if i < chars.len() && chars[i] == '[' {
                    // CDATA: skip until ]]>
                    i += 1;
                    while i + 2 < chars.len() {
                        if chars[i] == ']' && chars[i + 1] == ']' && chars[i + 2] == '>' {
                            i += 3;
                            break;
                        }
                        i += 1;
                    }
                } else {
                    // Comment or declaration: skip to the next '>'.
                    while i < chars.len() && chars[i] != '>' {
                        i += 1;
                    }
                    if i < chars.len() {
                        i += 1;
                    }
                }
            }
            '?' => {
                while i < chars.len() && chars[i] != '>' {
                    i += 1;
                }
                if i < chars.len() {
                    i += 1;
                }
            }
            '/' => {
                while i < chars.len() && chars[i] != '>' {
                    i += 1;
                }
                if i < chars.len() {
                    i += 1;
                }
                depth = depth.saturating_sub(1);
            }
            _ => {
                let mut self_closing = false;
                let mut quote: Option<char> = None;
                let mut last = '\0';
                while i < chars.len() {
                    let c = chars[i];
                    i += 1;
                    if let Some(q) = quote {
                        if c == q {
                            quote = None;
                        }
                    } else if c == '"' || c == '\'' {
                        quote = Some(c);
                    } else if c == '>' {
                        self_closing = last == '/';
                        break;
                    }
                    last = c;
                }
                if !self_closing {
                    depth += 1;
                    max_depth = max_depth.max(depth);
                }
            }
        }
    }
    Ok(max_depth)
}

fn map_feed(feed: &Feed, max_entries: usize) -> CompatFeed {
    let links: Vec<CompatLink> = feed.links.iter().map(map_link).collect();
    let link = feed
        .links
        .iter()
        .find(|l| l.rel.as_deref() == Some("alternate"))
        .or_else(|| feed.links.first())
        .map(|l| l.href.clone());
    CompatFeed {
        version: format!("{:?}", feed.feed_type).to_lowercase(),
        title: feed.title.as_ref().map(text_value),
        link,
        description: feed.description.as_ref().map(text_value),
        icon: feed.icon.as_ref().map(|i| i.uri.clone()),
        logo: feed.logo.as_ref().map(|i| i.uri.clone()),
        links,
        entries: feed
            .entries
            .iter()
            .take(max_entries)
            .map(map_entry)
            .collect(),
    }
}

fn map_entry(entry: &Entry) -> CompatEntry {
    let links: Vec<CompatLink> = entry.links.iter().map(map_link).collect();
    let link = entry
        .links
        .iter()
        .find(|l| l.rel.as_deref() == Some("alternate"))
        .or_else(|| entry.links.first())
        .map(|l| l.href.clone());
    let authors: Vec<CompatPerson> = entry.authors.iter().map(map_person).collect();
    let author = authors.first().and_then(|p| {
        p.name
            .clone()
            .or_else(|| p.email.clone())
            .or_else(|| p.uri.clone())
    });
    let credit = entry
        .contributors
        .first()
        .map(|p| {
            p.name
                .clone()
                .or_else(|| p.email.clone())
                .or_else(|| p.uri.clone())
                .unwrap_or_default()
        })
        .filter(|s| !s.is_empty());
    let content = entry
        .content
        .as_ref()
        .and_then(|c| {
            c.body.as_ref().map(|body| CompatText {
                media_type: c.content_type.as_str().to_string(),
                value: body.clone(),
            })
        })
        .into_iter()
        .collect();
    CompatEntry {
        id: entry.id.clone(),
        guid: entry.id.clone(),
        link,
        links,
        title: entry.title.as_ref().map(text_value).unwrap_or_default(),
        summary: entry.summary.as_ref().map(text_value),
        summary_detail: entry.summary.as_ref().map(|t| CompatText {
            media_type: t.content_type.as_str().to_string(),
            value: t.content.clone(),
        }),
        content,
        published: entry
            .published
            .as_ref()
            .and_then(date_string)
            .or_else(|| entry.updated.as_ref().and_then(date_string)),
        updated: entry.updated.as_ref().and_then(date_string),
        author,
        authors,
        credit,
        media_content: entry.media.iter().flat_map(map_media).take(15).collect(),
    }
}

fn map_link(link: &Link) -> CompatLink {
    CompatLink {
        rel: link.rel.clone(),
        media_type: link.media_type.clone(),
        href: link.href.clone(),
        title: link.title.clone(),
    }
}

fn map_person(person: &feed_rs::model::Person) -> CompatPerson {
    CompatPerson {
        name: person.name.clone(),
        email: person.email.clone(),
        uri: person.uri.clone(),
    }
}

fn map_media(media: &MediaObject) -> Vec<CompatMedia> {
    media
        .content
        .iter()
        .filter_map(|content| {
            let url = content.url.as_ref()?.to_string();
            let media_type = content
                .content_type
                .as_ref()
                .map(|t| t.as_str().to_string());
            let medium = media_type
                .as_ref()
                .and_then(|t| t.split('/').next())
                .map(|s| s.to_string());
            Some(CompatMedia {
                url,
                media_type,
                medium,
            })
        })
        .collect()
}

fn text_value(text: &Text) -> String {
    text.content.clone()
}

fn date_string(value: &jiff::ZonedDateTime) -> Option<String> {
    Some(value.timestamp().to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    const RSS: &[u8] = br#"<?xml version="1.0"?>
<rss version="2.0"><channel><title>Test</title><link>https://example.com/</link>
<description>Desc</description><item><title>Item</title><link>https://example.com/a</link>
<guid>g1</guid><description>Hello</description><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate>
</item></channel></rss>"#;

    #[test]
    fn parses_rss() {
        let out = parse(RSS, &Limits::default()).expect("rss parses");
        assert_eq!(out.feed.title.as_deref(), Some("Test"));
        assert_eq!(out.feed.entries.len(), 1);
        assert_eq!(out.feed.entries[0].guid, "g1");
        assert_eq!(
            out.feed.entries[0].link.as_deref(),
            Some("https://example.com/a")
        );
    }

    #[test]
    fn rejects_json_for_python_path() {
        let err = parse(
            br#"{"version":"https://jsonfeed.org/version/1.1"}"#,
            &Limits::default(),
        )
        .unwrap_err();
        assert_eq!(err.code, "unsupported_json");
    }

    #[test]
    fn rejects_doctype() {
        let err = parse(
            b"<!DOCTYPE feed [<!ENTITY x \"y\">]><rss/>",
            &Limits::default(),
        )
        .unwrap_err();
        assert_eq!(err.code, "unsupported_doctype");
    }

    #[test]
    fn limits_entries() {
        let mut xml = String::from("<rss version=\"2.0\"><channel><title>T</title>");
        for i in 0..5 {
            xml.push_str(&format!("<item><title>{i}</title></item>"));
        }
        xml.push_str("</channel></rss>");
        let limits = Limits {
            max_entries: 2,
            ..Default::default()
        };
        let out = parse(xml.as_bytes(), &limits).unwrap();
        assert_eq!(out.feed.entries.len(), 2);
        assert!(out.stats.entries_truncated);
    }

    #[test]
    fn rejects_excessive_depth() {
        let mut xml = String::from("<rss version=\"2.0\"><channel>");
        for _ in 0..80 {
            xml.push_str("<x>");
        }
        xml.push_str("</channel></rss>");
        let err = parse(xml.as_bytes(), &Limits::default()).unwrap_err();
        assert_eq!(err.code, "depth_exceeded");
    }
}
