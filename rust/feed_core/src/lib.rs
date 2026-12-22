//! Bounded, pure RSS/Atom parser for NewsBlur.
//!
//! The library never performs network, DNS, database, Redis or filesystem
//! access. It accepts bytes that the Python fetcher already downloaded and
//! returns a small, typed JSON document that the Python adapter can turn into
//! a feedparser-compatible object.

use feed_rs::model::{Entry, Feed, Link, LinkTarget, MediaObject, Text};
use flate2::read::GzDecoder;
use quick_xml::Reader;
use quick_xml::events::Event;
use serde::Serialize;
use std::io::{self, Read, Write};
use std::time::{Duration, Instant};

pub const SCHEMA: &str = "newsblur.feed_core.v2";
pub const PROTOCOL_VERSION: u32 = 2;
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

#[derive(Debug, Serialize, Default)]
pub struct Stats {
    pub input_bytes: usize,
    pub decompressed_bytes: usize,
    pub output_bytes: usize,
    pub entries: usize,
    pub entries_truncated: bool,
    pub max_depth: usize,
}

#[derive(Debug, Serialize)]
pub struct Success {
    pub schema: &'static str,
    pub protocol_version: u32,
    pub ok: bool,
    pub feed_type: String,
    pub feed: CompatFeed,
    pub stats: Stats,
}

#[derive(Debug, Serialize)]
pub struct Failure {
    pub schema: &'static str,
    pub protocol_version: u32,
    pub ok: bool,
    pub error: ParseError,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatFeed {
    pub version: String,
    pub title: Option<String>,
    pub title_detail: Option<CompatText>,
    pub link: Option<String>,
    pub links: Vec<CompatLink>,
    pub description: Option<String>,
    pub subtitle_detail: Option<CompatText>,
    pub language: Option<String>,
    pub ttl: Option<String>,
    pub updated: Option<String>,
    pub updated_parsed: Option<i64>,
    pub published: Option<String>,
    pub published_parsed: Option<i64>,
    pub author: Option<String>,
    pub author_detail: Option<CompatPerson>,
    pub authors: Vec<CompatPerson>,
    pub tags: Vec<CompatCategory>,
    pub icon: Option<String>,
    pub logo: Option<String>,
    pub entries: Vec<CompatEntry>,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatLink {
    pub rel: Option<String>,
    #[serde(rename = "type")]
    pub media_type: Option<String>,
    pub href: String,
    pub title: Option<String>,
    pub length: Option<String>,
    pub href_lang: Option<String>,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatEntry {
    pub id: String,
    pub guid: String,
    pub link: Option<String>,
    pub links: Vec<CompatLink>,
    pub title: String,
    pub title_detail: Option<CompatText>,
    pub summary: Option<String>,
    pub summary_detail: Option<CompatText>,
    pub content: Vec<CompatText>,
    pub published: Option<String>,
    pub published_parsed: Option<i64>,
    pub updated: Option<String>,
    pub updated_parsed: Option<i64>,
    pub author: Option<String>,
    pub author_detail: Option<CompatPerson>,
    pub authors: Vec<CompatPerson>,
    pub credit: Option<String>,
    pub contributors: Vec<CompatPerson>,
    pub tags: Vec<CompatCategory>,
    pub enclosures: Vec<CompatEnclosure>,
    pub media_content: Vec<CompatMedia>,
    pub language: Option<String>,
    pub base: Option<String>,
    pub source: Option<String>,
    pub rights: Option<String>,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatText {
    #[serde(rename = "type")]
    pub media_type: String,
    pub value: String,
    pub language: Option<String>,
    pub base: Option<String>,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatPerson {
    pub name: Option<String>,
    pub email: Option<String>,
    pub uri: Option<String>,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatCategory {
    pub term: String,
    pub scheme: Option<String>,
    pub label: Option<String>,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatMedia {
    pub url: String,
    #[serde(rename = "type")]
    pub media_type: Option<String>,
    pub medium: Option<String>,
    pub size: Option<u64>,
    pub width: Option<u32>,
    pub height: Option<u32>,
}

#[derive(Debug, Serialize, Default, Clone)]
pub struct CompatEnclosure {
    pub href: String,
    #[serde(rename = "type")]
    pub media_type: Option<String>,
    pub length: Option<String>,
}

#[derive(Debug, Default, Clone)]
struct RssGuid {
    raw: String,
    is_permalink: bool,
}

#[derive(Debug, Default)]
struct XmlScan {
    max_depth: usize,
    rss_enclosures: Vec<Vec<CompatEnclosure>>,
    rss_guids: Vec<Option<RssGuid>>,
    rss_media_mediums: Vec<Vec<Option<String>>>,
    rss_media_urls: Vec<Vec<Option<String>>>,
    entry_bases: Vec<Option<String>>,
    feed_base: Option<String>,
    feed_lang: Option<String>,
    rss_language: Option<String>,
    rss_link: Option<String>,
    capture_language: bool,
    capture_link: bool,
    entry_count: usize,
}

/// Parse one already-fetched feed document. Returns a typed JSON string.
pub fn parse_to_json(raw: &[u8], limits: &Limits) -> Result<String, ParseError> {
    parse_to_json_with_base(raw, limits, None)
}

pub fn parse_to_json_with_base(
    raw: &[u8],
    limits: &Limits,
    base_url: Option<&str>,
) -> Result<String, ParseError> {
    let mut result = parse_with_base(raw, limits, base_url)?;
    let mut json = String::new();
    for _ in 0..6 {
        json = to_bounded_json(&result, limits.max_output_bytes)?;
        let n = json.len();
        if result.stats.output_bytes == n {
            break;
        }
        result.stats.output_bytes = n;
    }
    Ok(json)
}

/// Parse bytes with explicit bounds. JSON Feed is intentionally rejected here:
/// the Python JSON path remains the single implementation for JSON feeds.
pub fn parse(raw: &[u8], limits: &Limits) -> Result<Success, ParseError> {
    parse_with_base(raw, limits, None)
}

pub fn parse_with_base(
    raw: &[u8],
    limits: &Limits,
    base_url: Option<&str>,
) -> Result<Success, ParseError> {
    let started = Instant::now();
    if raw.is_empty() {
        return Err(err("empty_input", "feed body is empty"));
    }
    if raw.len() > limits.max_input_bytes {
        return Err(err("input_too_large", "feed body exceeds the input limit"));
    }
    let (bytes, decompressed_bytes) = maybe_gunzip(raw, limits)?;
    check_timeout(started, limits)?;
    if is_json(&bytes) {
        return Err(err(
            "unsupported_json",
            "JSON feeds stay on the Python parser path",
        ));
    }
    ensure_supported_encoding(&bytes)?;
    let scan_bytes = bytes.strip_prefix(&[0xEF, 0xBB, 0xBF]).unwrap_or(&bytes);
    let scan = xml_preflight(scan_bytes, limits, started, base_url)?;
    check_timeout(started, limits)?;
    // Keep feed-rs from eagerly resolving media URLs: feedparser leaves
    // media:content/enclosure URLs raw, while links and IDs are resolved
    // explicitly below with the XML/base context. This keeps the comparison
    // on the same semantic stage.
    let parser = feed_rs::parser::Builder::new().build();
    let feed = parser.parse(&bytes[..]).map_err(|e| ParseError {
        code: "parse_error",
        message: e.to_string(),
    })?;
    check_timeout(started, limits)?;
    let feed_type = format!("{:?}", feed.feed_type).to_lowercase();
    let mut compat = map_feed(&feed, &feed_type, limits.max_entries, &scan, base_url);
    let entries = compat.entries.len();
    let entries_truncated = feed.entries.len() > limits.max_entries;
    compat.version = feed_type.clone();
    check_timeout(started, limits)?;
    Ok(Success {
        schema: SCHEMA,
        protocol_version: PROTOCOL_VERSION,
        ok: true,
        feed_type,
        feed: compat,
        stats: Stats {
            input_bytes: raw.len(),
            decompressed_bytes,
            output_bytes: 0,
            entries,
            entries_truncated,
            max_depth: scan.max_depth,
        },
    })
}

pub fn error_json(error: &ParseError) -> String {
    serde_json::to_string(&Failure {
        schema: SCHEMA,
        protocol_version: PROTOCOL_VERSION,
        ok: false,
        error: ParseError {
            code: error.code,
            message: error.message.clone(),
        },
    })
    .unwrap_or_else(|_| {
        "{\"schema\":\"newsblur.feed_core.v2\",\"protocol_version\":2,\"ok\":false,\"error\":{\"code\":\"serialize_error\",\"message\":\"could not serialize error\"}}".to_string()
    })
}

fn err(code: &'static str, message: &str) -> ParseError {
    ParseError {
        code,
        message: message.to_string(),
    }
}

fn check_timeout(started: Instant, limits: &Limits) -> Result<(), ParseError> {
    if started.elapsed() > Duration::from_millis(limits.timeout_ms.max(1)) {
        return Err(err("timeout", "feed parsing exceeded the time limit"));
    }
    Ok(())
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
    let len = out.len();
    Ok((out, len))
}

fn is_json(bytes: &[u8]) -> bool {
    let text = String::from_utf8_lossy(bytes);
    text.trim_start_matches(['\u{feff}', ' ', '\t', '\r', '\n'])
        .starts_with('{')
}

/// Rust deliberately supports UTF-8/ASCII only. Other encodings stay on the
/// Python parser path; the adapter records the fallback instead of guessing.
fn ensure_supported_encoding(bytes: &[u8]) -> Result<(), ParseError> {
    if bytes.starts_with(&[0xFF, 0xFE]) || bytes.starts_with(&[0xFE, 0xFF]) {
        return Err(err(
            "unsupported_encoding",
            "UTF-16 feeds stay on the Python parser path",
        ));
    }
    if std::str::from_utf8(bytes).is_err() {
        return Err(err(
            "unsupported_encoding",
            "non-UTF-8 feeds stay on the Python parser path",
        ));
    }
    let head = String::from_utf8_lossy(&bytes[..bytes.len().min(256)]).to_ascii_lowercase();
    if let Some(pos) = head.find("encoding=") {
        let rest = &head[pos + 9..];
        let quote = rest.chars().next();
        let value: String = match quote {
            Some('"') | Some('\'') => rest[1..]
                .split(['"', '\''])
                .next()
                .unwrap_or("")
                .to_string(),
            _ => rest
                .split_whitespace()
                .next()
                .unwrap_or("")
                .trim_end_matches('>')
                .to_string(),
        };
        if !matches!(value.as_str(), "utf-8" | "utf8" | "us-ascii" | "ascii") {
            return Err(err(
                "unsupported_encoding",
                "declared non-UTF-8 feeds stay on the Python parser path",
            ));
        }
    }
    Ok(())
}

/// A real XML event preflight. It rejects DTDs, unknown entities, excessive
/// nesting and malformed markup before feed-rs sees the document. It also
/// collects RSS `<enclosure>` attributes because feed-rs folds them into media.
fn media_content_element(e: &quick_xml::events::BytesStart<'_>) -> bool {
    let raw = e.name();
    let raw = raw.as_ref();
    raw.ends_with(":content")
        && e.attributes()
            .flatten()
            .any(|a| local_name(a.key.as_ref()) == "url")
}

fn media_medium(e: &quick_xml::events::BytesStart<'_>) -> Option<String> {
    e.attributes()
        .flatten()
        .find(|a| local_name(a.key.as_ref()) == "medium")
        .map(|a| a.value.to_string().trim().to_string())
}

fn media_url(e: &quick_xml::events::BytesStart<'_>) -> Option<String> {
    e.attributes()
        .flatten()
        .find(|a| local_name(a.key.as_ref()) == "url")
        .map(|a| a.value.to_string().trim().to_string())
}

fn xml_lang_value(e: &quick_xml::events::BytesStart<'_>) -> Option<String> {
    e.attributes().flatten().find_map(|a| {
        let key = a.key.as_ref().to_ascii_lowercase();
        if key == "lang" || key.ends_with(":lang") {
            let value = a.value.trim().to_string();
            if value.is_empty() { None } else { Some(value) }
        } else {
            None
        }
    })
}

fn xml_base_value(e: &quick_xml::events::BytesStart<'_>) -> Option<String> {
    e.attributes().flatten().find_map(|a| {
        let key = a.key.as_ref().to_ascii_lowercase();
        if key == "base" || key.ends_with(":base") {
            let value = a.value.trim().to_string();
            if value.is_empty() { None } else { Some(value) }
        } else {
            None
        }
    })
}

fn resolve_base(parent: Option<&str>, value: &str) -> String {
    match parent {
        Some(base) => resolve_url(base, value),
        None => value.to_string(),
    }
}

fn xml_preflight(
    bytes: &[u8],
    limits: &Limits,
    started: Instant,
    base_url: Option<&str>,
) -> Result<XmlScan, ParseError> {
    let mut reader = Reader::from_reader(bytes);
    reader.config_mut().trim_text(false);
    let mut buf = Vec::new();
    let mut stack: Vec<String> = Vec::new();
    let mut base_stack: Vec<Option<String>> = vec![base_url.map(str::to_string)];
    let mut depth: usize = 0;
    let mut scan = XmlScan::default();
    let mut root: Option<String> = None;
    let mut item_index: Option<usize> = None;
    let mut guid_index: Option<usize> = None;
    let mut guid_permalink = true;
    let mut guid_text = String::new();
    let mut events: usize = 0;

    loop {
        events += 1;
        if events.is_multiple_of(256) {
            check_timeout(started, limits)?;
        }
        let event = reader.read_event_into(&mut buf).map_err(|e| ParseError {
            code: "xml_error",
            message: e.to_string(),
        })?;
        match event {
            Event::Start(ref e) => {
                let name = local_name(e.name().as_ref());
                if root.is_none() {
                    root = Some(name.clone());
                }
                let inherited_base = base_stack.last().and_then(|b| b.as_deref());
                let element_base = xml_base_value(e)
                    .map(|value| resolve_base(inherited_base, &value))
                    .or_else(|| inherited_base.map(str::to_string));
                if root
                    .as_deref()
                    .is_some_and(|r| matches!(r, "rss" | "rdf" | "feed"))
                    && matches!(name.as_str(), "item" | "entry")
                {
                    scan.entry_count += 1;
                    if scan.entry_count > limits.max_entries {
                        return Err(err(
                            "too_many_entries",
                            "feed entries exceed the configured limit",
                        ));
                    }
                    scan.entry_bases.push(element_base.clone());
                }
                if matches!(name.as_str(), "channel" | "feed" | "rss" | "rdf")
                    && (name != "channel" && name != "feed" || scan.feed_base.is_none())
                {
                    scan.feed_base = element_base.clone();
                }
                if name == "channel" || name == "feed" {
                    scan.feed_base = element_base.clone();
                }
                if matches!(name.as_str(), "channel" | "feed")
                    && let Some(lang) = xml_lang_value(e)
                {
                    scan.feed_lang = Some(lang);
                }
                if root.as_deref() == Some("rss") && stack.last().is_some_and(|n| n == "channel") {
                    if name == "language" {
                        scan.capture_language = true;
                    } else if name == "link" {
                        scan.capture_link = true;
                    }
                }
                depth += 1;
                scan.max_depth = scan.max_depth.max(depth);
                if depth > limits.max_depth {
                    return Err(err(
                        "depth_exceeded",
                        "XML nesting exceeds the configured depth limit",
                    ));
                }
                if root.as_deref() == Some("rss")
                    && name == "item"
                    && stack.last().is_some_and(|n| n == "channel")
                {
                    scan.rss_enclosures.push(Vec::new());
                    scan.rss_guids.push(None);
                    scan.rss_media_mediums.push(Vec::new());
                    scan.rss_media_urls.push(Vec::new());
                    item_index = Some(scan.rss_enclosures.len() - 1);
                }
                if root.as_deref() == Some("rss")
                    && name == "enclosure"
                    && stack.last().is_some_and(|n| n == "item")
                    && item_index.is_some()
                    && let Some(enclosure) = enclosure_from(e)
                    && let Some(index) = item_index
                    && let Some(list) = scan.rss_enclosures.get_mut(index)
                {
                    list.push(enclosure);
                }
                if root.as_deref() == Some("rss")
                    && stack.last().is_some_and(|n| n == "item")
                    && item_index.is_some()
                    && media_content_element(e)
                    && let Some(index) = item_index
                    && let Some(list) = scan.rss_media_mediums.get_mut(index)
                {
                    list.push(media_medium(e));
                }
                if root.as_deref() == Some("rss")
                    && stack.last().is_some_and(|n| n == "item")
                    && item_index.is_some()
                    && media_content_element(e)
                    && let Some(index) = item_index
                    && let Some(list) = scan.rss_media_urls.get_mut(index)
                {
                    list.push(media_url(e));
                }
                if root.as_deref() == Some("rss")
                    && name == "guid"
                    && stack.last().is_some_and(|n| n == "item")
                    && item_index.is_some()
                {
                    guid_index = item_index;
                    guid_permalink = !e.attributes().flatten().any(|a| {
                        local_name(a.key.as_ref()) == "ispermalink"
                            && a.value.eq_ignore_ascii_case("false")
                    });
                    guid_text.clear();
                }
                base_stack.push(element_base);
                stack.push(name);
            }
            Event::Empty(ref e) => {
                let name = local_name(e.name().as_ref());
                if root.is_none() {
                    root = Some(name.clone());
                }
                let inherited_base = base_stack.last().and_then(|b| b.as_deref());
                let element_base = xml_base_value(e)
                    .map(|value| resolve_base(inherited_base, &value))
                    .or_else(|| inherited_base.map(str::to_string));
                if root
                    .as_deref()
                    .is_some_and(|r| matches!(r, "rss" | "rdf" | "feed"))
                    && matches!(name.as_str(), "item" | "entry")
                {
                    scan.entry_count += 1;
                    if scan.entry_count > limits.max_entries {
                        return Err(err(
                            "too_many_entries",
                            "feed entries exceed the configured limit",
                        ));
                    }
                    scan.entry_bases.push(element_base);
                }
                if root.as_deref() == Some("rss") && name == "item" {
                    scan.rss_enclosures.push(Vec::new());
                    scan.rss_guids.push(None);
                    scan.rss_media_mediums.push(Vec::new());
                    scan.rss_media_urls.push(Vec::new());
                    item_index = Some(scan.rss_enclosures.len() - 1);
                }
                if root.as_deref() == Some("rss")
                    && stack.last().is_some_and(|n| n == "item")
                    && item_index.is_some()
                    && media_content_element(e)
                    && let Some(index) = item_index
                    && let Some(list) = scan.rss_media_mediums.get_mut(index)
                {
                    list.push(media_medium(e));
                }
                if root.as_deref() == Some("rss")
                    && stack.last().is_some_and(|n| n == "item")
                    && item_index.is_some()
                    && media_content_element(e)
                    && let Some(index) = item_index
                    && let Some(list) = scan.rss_media_urls.get_mut(index)
                {
                    list.push(media_url(e));
                }
                if root.as_deref() == Some("rss")
                    && name == "enclosure"
                    && stack.last().is_some_and(|n| n == "item")
                    && let Some(enclosure) = enclosure_from(e)
                    && let Some(index) = item_index
                    && let Some(list) = scan.rss_enclosures.get_mut(index)
                {
                    list.push(enclosure);
                }
            }
            Event::End(ref e) => {
                let name = local_name(e.name().as_ref());
                depth = depth.saturating_sub(1);
                if name == "guid" {
                    if let Some(index) = guid_index.take()
                        && let Some(slot) = scan.rss_guids.get_mut(index)
                    {
                        *slot = Some(RssGuid {
                            raw: guid_text.trim().to_string(),
                            is_permalink: guid_permalink,
                        });
                    }
                    guid_text.clear();
                }
                if name == "item" {
                    item_index = None;
                }
                if name == "language" && scan.capture_language {
                    scan.capture_language = false;
                    if let Some(value) = scan.rss_language.as_mut() {
                        *value = value.trim().to_string();
                    }
                }
                if name == "link" && scan.capture_link {
                    scan.capture_link = false;
                    if let Some(value) = scan.rss_link.as_mut() {
                        *value = value.trim().to_string();
                    }
                }
                base_stack.pop();
                stack.pop();
            }
            Event::Text(ref e) => {
                if guid_index.is_some() {
                    guid_text.push_str(e.as_ref());
                }
                if scan.capture_language {
                    scan.rss_language
                        .get_or_insert_with(String::new)
                        .push_str(e.as_ref());
                }
                if scan.capture_link {
                    scan.rss_link
                        .get_or_insert_with(String::new)
                        .push_str(e.as_ref());
                }
            }
            Event::CData(ref e) => {
                if guid_index.is_some() {
                    guid_text.push_str(e.as_ref());
                }
                if scan.capture_language {
                    scan.rss_language
                        .get_or_insert_with(String::new)
                        .push_str(e.as_ref());
                }
                if scan.capture_link {
                    scan.rss_link
                        .get_or_insert_with(String::new)
                        .push_str(e.as_ref());
                }
            }
            Event::DocType(_) => {
                return Err(err(
                    "unsupported_doctype",
                    "DOCTYPE declarations are rejected",
                ));
            }
            Event::GeneralRef(ref e) => {
                let name = e.as_ref();
                let allowed =
                    matches!(name, "amp" | "lt" | "gt" | "quot" | "apos") || name.starts_with('#');
                if !allowed {
                    return Err(err(
                        "unsupported_entity",
                        "custom XML entities are rejected",
                    ));
                }
                if guid_index.is_some() {
                    let decoded = match name {
                        "amp" => Some('&'),
                        "lt" => Some('<'),
                        "gt" => Some('>'),
                        "quot" => Some('"'),
                        "apos" => Some('\''),
                        _ if name.starts_with("#x") || name.starts_with("#X") => {
                            u32::from_str_radix(&name[2..], 16)
                                .ok()
                                .and_then(char::from_u32)
                        }
                        _ if name.starts_with('#') => {
                            name[1..].parse::<u32>().ok().and_then(char::from_u32)
                        }
                        _ => None,
                    };
                    if let Some(ch) = decoded {
                        guid_text.push(ch);
                    }
                }
            }
            Event::Eof => break,
            _ => {}
        }
        buf.clear();
    }
    if stack.is_empty() && depth == 0 && root.is_some() {
        Ok(scan)
    } else {
        Err(err("xml_error", "XML document did not close cleanly"))
    }
}

fn local_name(raw: &str) -> String {
    raw.rsplit(':').next().unwrap_or(raw).to_ascii_lowercase()
}

fn enclosure_from(e: &quick_xml::events::BytesStart<'_>) -> Option<CompatEnclosure> {
    let mut href = None;
    let mut media_type = None;
    let mut length = None;
    for attr in e.attributes().flatten() {
        let key = local_name(attr.key.as_ref());
        let value = attr.value.as_ref().to_string();
        match key.as_str() {
            "url" => href = Some(value),
            "type" => media_type = Some(value),
            "length" => length = Some(value),
            _ => {}
        }
    }
    href.map(|href| CompatEnclosure {
        href,
        media_type,
        length,
    })
}

fn map_feed(
    feed: &Feed,
    feed_type: &str,
    max_entries: usize,
    scan: &XmlScan,
    base_url: Option<&str>,
) -> CompatFeed {
    let feed_base = scan.feed_base.as_deref().or(base_url);
    let mut links: Vec<CompatLink> = feed
        .links
        .iter()
        .filter(|link| !(feed_type.starts_with("rss") && is_comment_link(link)))
        .map(|link| map_link(link, feed_base))
        .collect();
    let raw_rss_link = feed_type
        .starts_with("rss")
        .then_some(scan.rss_link.as_deref())
        .flatten()
        .filter(|value| !value.is_empty());
    if let Some(raw) = raw_rss_link {
        for link in &mut links {
            if link.rel.as_deref() == Some("alternate") {
                link.href = raw.to_string();
            }
        }
    }
    let link = raw_rss_link.map(str::to_string).or_else(|| {
        links
            .iter()
            .find(|l| l.rel.as_deref() == Some("alternate"))
            .or_else(|| links.first())
            .map(|l| l.href.clone())
    });
    let authors: Vec<CompatPerson> = feed.authors.iter().map(map_person).collect();
    let author = authors.first().map(|p| person_author(p, feed_type));
    CompatFeed {
        version: feed_type.to_string(),
        title: feed.title.as_ref().map(text_value),
        title_detail: feed.title.as_ref().map(|text| {
            map_text(
                text,
                feed_base,
                if feed_type == "atom" {
                    feed.language.as_deref()
                } else {
                    None
                },
            )
        }),
        link,
        links,
        description: feed.description.as_ref().map(text_value),
        subtitle_detail: feed.description.as_ref().map(|text| {
            let mut detail = map_text(
                text,
                feed_base,
                if feed_type == "atom" {
                    feed.language.as_deref()
                } else {
                    None
                },
            );
            if feed_type != "atom" {
                detail.media_type = "text/html".to_string();
            }
            detail
        }),
        language: scan
            .rss_language
            .clone()
            .filter(|value| !value.is_empty())
            .or_else(|| scan.feed_lang.clone())
            .or_else(|| feed.language.clone()),
        ttl: feed.ttl.map(|n| n.to_string()),
        updated: feed.updated.as_ref().and_then(date_string),
        updated_parsed: feed.updated.as_ref().map(parsed_epoch),
        published: feed.published.as_ref().and_then(date_string),
        published_parsed: feed.published.as_ref().map(parsed_epoch),
        author,
        author_detail: authors.first().cloned(),
        authors,
        tags: feed.categories.iter().map(map_category).collect(),
        icon: feed.icon.as_ref().map(|i| i.uri.clone()),
        logo: feed.logo.as_ref().map(|i| i.uri.clone()),
        entries: feed
            .entries
            .iter()
            .take(max_entries)
            .enumerate()
            .map(|(index, entry)| {
                let entry_base = scan
                    .entry_bases
                    .get(index)
                    .and_then(|b| b.as_deref())
                    .or(feed_base);
                map_entry(
                    entry,
                    feed_type,
                    scan.rss_enclosures.get(index),
                    scan.rss_guids.get(index).and_then(|g| g.as_ref()),
                    scan.rss_media_mediums.get(index),
                    scan.rss_media_urls.get(index),
                    if feed_type == "atom" {
                        feed.language.as_deref()
                    } else {
                        None
                    },
                    entry_base,
                )
            })
            .collect(),
    }
}

#[allow(clippy::too_many_arguments)]
fn map_entry(
    entry: &Entry,
    feed_type: &str,
    rss_enclosures: Option<&Vec<CompatEnclosure>>,
    rss_guid: Option<&RssGuid>,
    rss_media_mediums: Option<&Vec<Option<String>>>,
    rss_media_urls: Option<&Vec<Option<String>>>,
    text_language: Option<&str>,
    base_url: Option<&str>,
) -> CompatEntry {
    let links: Vec<CompatLink> = entry
        .links
        .iter()
        .filter(|link| !(feed_type.starts_with("rss") && is_comment_link(link)))
        .map(|link| map_link(link, base_url))
        .collect();
    let link = links
        .iter()
        .find(|l| l.rel.as_deref() == Some("alternate"))
        .or_else(|| links.first())
        .map(|l| l.href.clone());
    let authors: Vec<CompatPerson> = entry.authors.iter().map(map_person).collect();
    let author = authors.last().map(|p| person_author(p, feed_type));
    let contributors: Vec<CompatPerson> = entry.contributors.iter().map(map_person).collect();
    let credit = entry
        .media
        .iter()
        .flat_map(|media| media.credits.iter())
        .map(|credit| credit.entity.clone())
        .next()
        .or_else(|| contributors.first().map(|p| person_author(p, feed_type)));
    let content = entry
        .content
        .as_ref()
        .and_then(|c| {
            c.body.as_ref().map(|body| CompatText {
                media_type: c.content_type.as_str().to_string(),
                value: body.clone(),
                language: text_language.map(str::to_string),
                base: base_url.map(str::to_string),
            })
        })
        .into_iter()
        .collect();
    let enclosures = if feed_type.starts_with("rss") {
        rss_enclosures.cloned().unwrap_or_default()
    } else {
        entry
            .links
            .iter()
            .filter(|l| l.rel.as_deref() == Some("enclosure"))
            .map(|l| CompatEnclosure {
                href: l.href.clone(),
                media_type: l.media_type.clone(),
                length: l.length.map(|n| n.to_string()),
            })
            .collect()
    };
    let resolved_id = match (feed_type, rss_guid, base_url) {
        ("rss2", Some(guid), Some(base)) if guid.is_permalink => resolve_url(base, &guid.raw),
        ("atom", _, Some(base)) if !entry.id.is_empty() => resolve_url(base, &entry.id),
        _ => entry.id.clone(),
    };
    let (id, guid) = if feed_type == "rss1" {
        match link.clone() {
            Some(link) => (link.clone(), link),
            None => (entry.id.clone(), entry.id.clone()),
        }
    } else {
        (resolved_id.clone(), resolved_id)
    };
    // feed-rs folds RSS enclosures into media content. Their raw href must
    // follow the raw media:content URLs so the parity stage matches
    // feedparser, which leaves both kinds of media URL unresolved.
    let mut media_mediums = rss_media_mediums.cloned().unwrap_or_default();
    let mut media_urls = rss_media_urls.cloned().unwrap_or_default();
    if feed_type.starts_with("rss") {
        for enclosure in rss_enclosures.into_iter().flatten() {
            media_mediums.push(None);
            media_urls.push(Some(enclosure.href.clone()));
        }
    }
    CompatEntry {
        id,
        guid,
        link,
        links,
        title: entry.title.as_ref().map(text_value).unwrap_or_default(),
        title_detail: entry
            .title
            .as_ref()
            .map(|text| map_text(text, base_url, text_language)),
        summary: entry.summary.as_ref().map(text_value),
        summary_detail: entry.summary.as_ref().map(|text| {
            let mut detail = map_text(text, base_url, text_language);
            if feed_type != "atom" {
                detail.media_type = "text/html".to_string();
            }
            detail
        }),
        content,
        published: entry.published.as_ref().and_then(date_string),
        published_parsed: entry.published.as_ref().map(parsed_epoch),
        updated: entry.updated.as_ref().and_then(date_string),
        updated_parsed: entry.updated.as_ref().map(parsed_epoch),
        author,
        author_detail: authors.last().cloned(),
        authors,
        credit,
        contributors,
        tags: entry.categories.iter().map(map_category).collect(),
        enclosures,
        media_content: {
            let mut result = Vec::new();
            let mut offset = 0usize;
            for media in &entry.media {
                let count = media.content.len();
                let slice = &media_mediums
                    [offset.min(media_mediums.len())..(offset + count).min(media_mediums.len())];
                let raw_urls = &media_urls
                    [offset.min(media_urls.len())..(offset + count).min(media_urls.len())];
                result.extend(map_media(media, slice, raw_urls));
                offset += count;
                if result.len() >= 15 {
                    break;
                }
            }
            result.truncate(15);
            result
        },
        language: entry.language.clone(),
        base: entry.base.clone(),
        source: entry.source.clone(),
        rights: entry.rights.as_ref().map(text_value),
    }
}

fn resolve_url(base: &str, value: &str) -> String {
    if let Ok(base) = url::Url::parse(base)
        && let Ok(joined) = base.join(value)
    {
        return joined.to_string();
    }
    value.to_string()
}

fn is_comment_link(link: &Link) -> bool {
    matches!(
        link.target,
        Some(LinkTarget::Comments | LinkTarget::CommentsFeed)
    )
}

fn map_link(link: &Link, base: Option<&str>) -> CompatLink {
    let rel = link.rel.clone().or_else(|| Some("alternate".to_string()));
    let media_type = link.media_type.clone().or_else(|| match rel.as_deref() {
        Some("alternate") | Some("replies") | Some("comments") => Some("text/html".to_string()),
        Some("self") => Some("application/atom+xml".to_string()),
        _ => None,
    });
    let href = match base {
        Some(base) => resolve_url(base, &link.href),
        None => link.href.clone(),
    };
    CompatLink {
        rel,
        media_type,
        href,
        title: link.title.clone(),
        length: link.length.map(|n| n.to_string()),
        href_lang: link.href_lang.clone(),
    }
}

fn map_person(person: &feed_rs::model::Person) -> CompatPerson {
    CompatPerson {
        name: person.name.clone(),
        email: person.email.clone(),
        uri: person.uri.clone(),
    }
}

fn person_author(person: &CompatPerson, feed_type: &str) -> String {
    if feed_type.starts_with("rss")
        && let Some(email) = person.email.as_ref().filter(|s| !s.is_empty())
    {
        return match person.name.as_ref().filter(|s| !s.is_empty()) {
            Some(name) => format!("{email} ({name})"),
            None => email.clone(),
        };
    }
    person
        .name
        .clone()
        .or_else(|| person.email.clone())
        .or_else(|| person.uri.clone())
        .unwrap_or_default()
}

fn map_category(category: &feed_rs::model::Category) -> CompatCategory {
    CompatCategory {
        term: category.term.clone(),
        scheme: category.scheme.clone(),
        label: category.label.clone(),
    }
}

fn map_media(
    media: &MediaObject,
    mediums: &[Option<String>],
    raw_urls: &[Option<String>],
) -> Vec<CompatMedia> {
    media
        .content
        .iter()
        .enumerate()
        .filter_map(|(index, content)| {
            let url = raw_urls
                .get(index)
                .and_then(|value| value.clone())
                .or_else(|| content.url.as_ref().map(|u| u.to_string()))?;
            let media_type = content
                .content_type
                .as_ref()
                .map(|t| t.as_str().to_string());
            Some(CompatMedia {
                url,
                media_type,
                medium: mediums.get(index).cloned().flatten(),
                size: content.size,
                width: content.width,
                height: content.height,
            })
        })
        .collect()
}

fn map_text(text: &Text, base: Option<&str>, language: Option<&str>) -> CompatText {
    CompatText {
        media_type: text.content_type.as_str().to_string(),
        value: text.content.clone(),
        language: language.map(str::to_string),
        base: base.map(str::to_string),
    }
}

fn text_value(text: &Text) -> String {
    text.content.clone()
}

fn date_string(value: &jiff::ZonedDateTime) -> Option<String> {
    Some(value.timestamp().to_string())
}

fn parsed_epoch(value: &jiff::ZonedDateTime) -> i64 {
    value.timestamp().as_second()
}

struct LimitedWriter {
    buf: Vec<u8>,
    limit: usize,
    exceeded: bool,
}

impl Write for LimitedWriter {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        if self.buf.len().saturating_add(data.len()) > self.limit {
            self.exceeded = true;
            return Err(io::Error::other("output limit exceeded"));
        }
        self.buf.extend_from_slice(data);
        Ok(data.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn to_bounded_json<T: Serialize>(value: &T, limit: usize) -> Result<String, ParseError> {
    let mut writer = LimitedWriter {
        buf: Vec::new(),
        limit,
        exceeded: false,
    };
    if let Err(e) = serde_json::to_writer(&mut writer, value) {
        if writer.exceeded {
            return Err(err(
                "output_too_large",
                "serialized feed exceeds the output limit",
            ));
        }
        return Err(err("serialize_error", &e.to_string()));
    }
    String::from_utf8(writer.buf).map_err(|e| err("serialize_error", &e.to_string()))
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
        assert_eq!(out.schema, SCHEMA);
        assert_eq!(out.protocol_version, 2);
        assert_eq!(out.feed.title.as_deref(), Some("Test"));
        assert_eq!(out.feed.entries.len(), 1);
        assert_eq!(out.feed.entries[0].guid, "g1");
        assert_eq!(
            out.feed.entries[0].link.as_deref(),
            Some("https://example.com/a")
        );
        assert!(out.feed.entries[0].published_parsed.is_some());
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
        let err = parse(xml.as_bytes(), &limits).unwrap_err();
        assert_eq!(err.code, "too_many_entries");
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

    #[test]
    fn rejects_output_over_limit() {
        let limits = Limits {
            max_output_bytes: 64,
            ..Default::default()
        };
        let err = parse_to_json(RSS, &limits).unwrap_err();
        assert_eq!(err.code, "output_too_large");
    }

    #[test]
    fn rejects_custom_entity() {
        let err = parse(
            b"<rss version=\"2.0\"><channel><title>&custom;</title></channel></rss>",
            &Limits::default(),
        )
        .unwrap_err();
        assert_eq!(err.code, "unsupported_entity");
    }

    #[test]
    fn rejects_utf16() {
        let err = parse(&[0xFF, 0xFE, 0x3C, 0x00], &Limits::default()).unwrap_err();
        assert_eq!(err.code, "unsupported_encoding");
    }
}
