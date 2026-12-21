use feed_core::{Limits, parse};

#[test]
fn rejects_entity_declaration() {
    let err = parse(
        b"<!DOCTYPE x [<!ENTITY a \"b\">]><rss version=\"2.0\"/>",
        &Limits::default(),
    )
    .unwrap_err();
    assert_eq!(err.code, "unsupported_doctype");
}

#[test]
fn rejects_deep_nesting() {
    let mut xml = String::from("<rss version=\"2.0\"><channel>");
    for _ in 0..100 {
        xml.push_str("<a>");
    }
    xml.push_str("</channel></rss>");
    let err = parse(xml.as_bytes(), &Limits::default()).unwrap_err();
    assert_eq!(err.code, "depth_exceeded");
}

#[test]
fn rejects_oversized_input_before_parse() {
    let limits = Limits {
        max_input_bytes: 16,
        ..Default::default()
    };
    let err = parse(b"<rss version=\"2.0\"><channel></channel></rss>", &limits).unwrap_err();
    assert_eq!(err.code, "input_too_large");
}

#[test]
fn parses_atom() {
    let atom = br#"<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom Test</title>
<link href="https://example.com/"/><entry><id>tag:example.com,2024:1</id>
<title>Entry</title><link href="https://example.com/1"/><updated>2024-01-01T00:00:00Z</updated>
<summary>Summary</summary></entry></feed>"#;
    let out = parse(atom, &Limits::default()).unwrap();
    assert_eq!(out.feed.title.as_deref(), Some("Atom Test"));
    assert_eq!(out.feed.entries.len(), 1);
}
