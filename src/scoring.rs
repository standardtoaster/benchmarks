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

/// Extract all numbers from text and check if any match `expected` within `tolerance` ratio.
///
/// Handles comma-separated numbers (e.g. "1,234") and decimals. Finds the number closest to
/// `expected` and returns pass if `|actual - expected| / |expected| <= tolerance`.
/// When `expected == 0.0`, passes only if an exact zero is found in the text.
///
/// Note: the regex does not match negative numbers. All extracted values are non-negative.
pub fn numeric_match(expected: f64, tolerance: f64, actual: &str) -> BenchScore {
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

    if expected == 0.0 {
        if numbers.iter().any(|&n| n == 0.0) {
            return BenchScore::pass();
        } else {
            return BenchScore::fail(format!(
                "expected 0, but found numbers: {}",
                numbers
                    .iter()
                    .map(|n| n.to_string())
                    .collect::<Vec<_>>()
                    .join(", ")
            ));
        }
    }

    let closest = numbers
        .iter()
        .copied()
        .min_by(|a, b| {
            let da = (a - expected).abs();
            let db = (b - expected).abs();
            da.partial_cmp(&db).unwrap_or(std::cmp::Ordering::Equal)
        })
        .unwrap(); // safe: numbers is non-empty

    let error_ratio = (closest - expected).abs() / expected.abs();
    if error_ratio <= tolerance {
        BenchScore::pass()
    } else {
        BenchScore::fail(format!(
            "expected {expected} (±{tol_pct:.0}%), closest was {closest} (error {err_pct:.1}%)",
            tol_pct = tolerance * 100.0,
            err_pct = error_ratio * 100.0,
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
        let score = numeric_match(4.0, 0.05, "There are 4 critical commitments.");
        assert_eq!(score.value, 1.0);
        assert_eq!(score.label, "pass");
    }

    #[test]
    fn test_numeric_match_within_tolerance() {
        let score = numeric_match(10.0, 0.2, "I found about 11 items total.");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_numeric_match_outside_tolerance() {
        let score = numeric_match(10.0, 0.05, "There are 15 items.");
        assert_eq!(score.value, 0.0);
    }

    #[test]
    fn test_numeric_match_no_numbers() {
        let score = numeric_match(5.0, 0.05, "No numbers in this response.");
        assert_eq!(score.value, 0.0);
        assert!(score.details.as_deref().unwrap().contains("no numbers"));
    }

    #[test]
    fn test_numeric_match_multiple_picks_closest() {
        let score = numeric_match(4.0, 0.05, "We have 10 total, 4 critical, 3 low.");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_numeric_match_zero_expected() {
        let score = numeric_match(0.0, 0.05, "There are 0 blocked items.");
        assert_eq!(score.value, 1.0);
    }

    #[test]
    fn test_numeric_match_zero_expected_nonzero_actual() {
        let score = numeric_match(0.0, 0.05, "Found 3 items.");
        assert_eq!(score.value, 0.0);
    }
}
