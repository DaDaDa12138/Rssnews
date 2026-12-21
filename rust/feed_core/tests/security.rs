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

#[test]
fn rejects_empty_input() {
    let err = parse(b"", &Limits::default()).unwrap_err();
    assert_eq!(err.code, "empty_input");
}

#[test]
fn rejects_corrupt_gzip() {
    let err = parse(&[0x1f, 0x8b, 0x08, 0x00, 0xff], &Limits::default()).unwrap_err();
    assert_eq!(err.code, "gzip_error");
}

#[test]
fn accepts_valid_gzip() {
    use std::io::Write;
    let mut encoder = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
    encoder
        .write_all(b"<rss version=\"2.0\"><channel><title>Gzip</title></channel></rss>")
        .unwrap();
    let raw = encoder.finish().unwrap();
    let out = parse(&raw, &Limits::default()).unwrap();
    assert_eq!(out.feed.title.as_deref(), Some("Gzip"));
}

#[test]
fn rejects_gzip_bomb_over_decompressed_limit() {
    use std::io::Write;
    let mut encoder = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::best());
    let mut body = b"<rss version=\"2.0\"><channel><title>Big</title>".to_vec();
    body.extend(std::iter::repeat_n(b'x', 2048));
    body.extend_from_slice(b"</channel></rss>");
    encoder.write_all(&body).unwrap();
    let raw = encoder.finish().unwrap();
    let limits = Limits {
        max_input_bytes: 512,
        ..Default::default()
    };
    let err = parse(&raw, &limits).unwrap_err();
    assert_eq!(err.code, "decompressed_too_large");
}

#[test]
fn rejects_too_many_entries_before_feed_rs() {
    let mut xml = String::from("<rss version=\"2.0\"><channel><title>T</title>");
    for i in 0..6 {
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
fn does_not_reject_doctype_text_in_cdata_or_description() {
    let xml = br#"<rss version="2.0"><channel><title>Safe</title><description><![CDATA[do not use DOCTYPE here]]></description><item><title>Item</title><description>ENTITY text is fine</description></item></channel></rss>"#;
    let out = parse(xml, &Limits::default()).unwrap();
    assert_eq!(out.feed.entries.len(), 1);
}

#[test]
fn parses_quoted_gt_in_enclosure_attribute() {
    let xml = br#"<rss version="2.0"><channel><title>T</title><item><title>I</title><enclosure url="https://example.com/a.mp3?x=1&gt;2" type="audio/mpeg" length="1"/></item></channel></rss>"#;
    let out = parse(xml, &Limits::default()).unwrap();
    assert_eq!(out.feed.entries.len(), 1);
}

#[test]
fn output_limit_is_enforced_by_library() {
    let mut xml = String::from("<rss version=\"2.0\"><channel><title>T</title>");
    xml.push_str("<item><title>");
    xml.push_str(&"x".repeat(2048));
    xml.push_str("</title></item></channel></rss>");
    let limits = Limits {
        max_output_bytes: 512,
        ..Default::default()
    };
    let err = feed_core::parse_to_json(xml.as_bytes(), &limits).unwrap_err();
    assert_eq!(err.code, "output_too_large");
}

#[test]
fn parses_rss1_rdf() {
    let rdf = br#"<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel rdf:about="https://example.com/"><title>RDF</title><link>https://example.com/</link><description>D</description></channel><item rdf:about="https://example.com/1"><title>RDF Item</title><link>https://example.com/1</link><description>Body</description><dc:creator>Alice</dc:creator></item></rdf:RDF>"#;
    let out = parse(rdf, &Limits::default()).unwrap();
    assert_eq!(out.feed.title.as_deref(), Some("RDF"));
    assert_eq!(out.feed.entries.len(), 1);
}
