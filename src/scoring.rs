use regex::Regex;

use crate::suite::BenchScore;

/// Normalize an answer string for comparison: lowercase, trim whitespace,
/// strip trailing punctuation, collapse internal whitespace.
pub fn normalize_answer(s: &str) -> String {
    let trimmed = s.trim().to_lowercase();
    let collapsed: String = trimmed.split_whitespace().collect::<Vec<_>>().join(" ");
    collapsed.trim_end_matches(['.', ',', ';', '!']).to_string()
}

/// Exact match after normalization.
pub fn exact_match(expected: &str, actual: &str) -> BenchScore {
    let norm_expected = normalize_answer(expected);
    let norm_actual = normalize_answer(actual);
    if norm_expected == norm_actual {
        BenchScore::pass()
    } else {
        BenchScore::fail(format!(
            "expected \"{norm_expected}\", got \"{norm_actual}\""
        ))
    }
}

/// Check if the actual answer contains the expected substring (normalized).
pub fn contains_match(expected_substring: &str, actual: &str) -> BenchScore {
    let norm_expected = normalize_answer(expected_substring);
    let norm_actual = normalize_answer(actual);
    if norm_actual.contains(&norm_expected) {
        BenchScore::pass()
    } else {
        BenchScore::fail(format!("response does not contain \"{norm_expected}\""))
    }
}

/// Check if the actual answer matches a regex pattern.
pub fn regex_match(pattern: &str, actual: &str) -> BenchScore {
    match Regex::new(pattern) {
        Ok(re) => {
            if re.is_match(actual) {
                BenchScore::pass()
            } else {
                BenchScore::fail(format!("response does not match pattern /{pattern}/"))
            }
        }
        Err(e) => BenchScore::fail(format!("invalid regex pattern: {e}")),
    }
}

/// Extract all numbers from text and pass if any equals `expected` exactly.
///
/// Handles comma-separated numbers (e.g. "1,234") and decimals. Comparison uses f64
/// equality, which is bit-exact for integers and for decimals that round-trip through
/// `str::parse::<f64>` and `serde_json` (the path the assertion takes).
///
/// Note: the regex does not match negative numbers. All extracted values are non-negative.
pub fn numeric_match(expected: f64, actual: &str) -> BenchScore {
    // Match numbers with optional commas as thousands separators and optional decimal part.
    let re = Regex::new(r"\d[\d,]*(?:\.\d+)?").expect("numeric regex is valid");
    let numbers: Vec<f64> = re
        .find_iter(actual)
        .filter_map(|m| {
            let s = m.as_str().replace(',', "");
            s.parse::<f64>().ok()
        })
        .collect();

    if numbers.is_empty() {
        return BenchScore::fail("no numbers found in response");
    }

    if numbers.iter().any(|&n| n == expected) {
        BenchScore::pass()
    } else {
        BenchScore::fail(format!(
            "expected {expected}, found numbers: {}",
            numbers
                .iter()
                .map(|n| n.to_string())
                .collect::<Vec<_>>()
                .join(", ")
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_normalize_answer() {
        assert_eq!(normalize_answer("  Hello   World.  "), "hello world");
        assert_eq!(normalize_answer("Yes!"), "yes");
        assert_eq!(normalize_answer("42"), "42");
        assert_eq!(normalize_answer("  "), "");
    }

    #[test]
    fn test_exact_match_pass() {
        let score = exact_match("Hello World", "  hello   world.  ");
        assert_eq!(score.value, 1.0);
        assert_eq!(score.label, "pass");
    }

    #[test]
    fn test_exact_match_fail() {
        let score = exact_match("hello", "world");
        assert_eq!(score.value, 0.0);
        assert_eq!(score.label, "fail");
    }

    #[test]
    fn test_contains_match_pass() {
        let score = contains_match("world", "Hello World!");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_contains_match_fail() {
        let score = contains_match("xyz", "Hello World!");
        assert_eq!(score.value, 0.0);
    }

    #[test]
    fn test_regex_match_pass() {
        let score = regex_match(r"\d{4}", "The year is 2024.");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_regex_match_fail() {
        let score = regex_match(r"\d{4}", "No numbers here.");
        assert_eq!(score.value, 0.0);
    }

    #[test]
    fn test_regex_match_invalid_pattern() {
        let score = regex_match(r"[invalid", "anything");
        assert_eq!(score.value, 0.0);
        assert!(
            score
                .details
                .as_deref()
                .unwrap_or("")
                .contains("invalid regex")
        );
    }

    #[test]
    fn test_numeric_match_exact() {
        let score = numeric_match(4.0, "There are 4 critical commitments.");
        assert_eq!(score.value, 1.0);
        assert_eq!(score.label, "pass");
    }

    #[test]
    fn test_numeric_match_off_by_one() {
        let score = numeric_match(10.0, "I found 11 items total.");
        assert_eq!(score.value, 0.0);
    }

    #[test]
    fn test_numeric_match_no_match() {
        let score = numeric_match(10.0, "There are 15 items.");
        assert_eq!(score.value, 0.0);
    }

    #[test]
    fn test_numeric_match_no_numbers() {
        let score = numeric_match(5.0, "No numbers in this response.");
        assert_eq!(score.value, 0.0);
        assert!(score.details.as_deref().unwrap().contains("no numbers"));
    }

    #[test]
    fn test_numeric_match_multiple_finds_match() {
        let score = numeric_match(4.0, "We have 10 total, 4 critical, 3 low.");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_numeric_match_decimal() {
        let score = numeric_match(1234.56, "Total spend was 1,234.56 GBP.");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_numeric_match_zero_expected() {
        let score = numeric_match(0.0, "There are 0 blocked items.");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_numeric_match_zero_expected_nonzero_actual() {
        let score = numeric_match(0.0, "Found 3 items.");
        assert_eq!(score.value, 0.0);
    }
}
