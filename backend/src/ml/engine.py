import os
import sys
import json
import re
import pickle
import sqlite3
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score

# Configuration paths
DEFAULT_MODEL_DIR = os.path.join(os.path.dirname(__file__), "models")
DEFAULT_MODEL_PATH = os.path.join(DEFAULT_MODEL_DIR, "ml_model.pkl")

# Supported mistake categories
MISTAKE_CATEGORIES = [
    "missing_await",
    "double_equals",
    "nullable_access",
    "variable_shadowing",
    "off_by_one_loop",
    "no_error_handling",
    "array_mutation",
    "var_usage",
    "console_log_left",
    "empty_catch",
    "hardcoded_secret",
    "insecure_randomness",
    "dangerous_eval",
    "dangerous_shell_exec",
    "sql_string_interpolation",
    "parameter_mutation",
    "broad_exception",
    "duplicate_branch",
    "missing_default_switch",
    "unsafe_json_parse"
]

DELIMITER_PAIRS = {
    "(": ")",
    "[": "]",
    "{": "}",
}

MODEL_VERSION = 3

CATEGORY_BASE_THRESHOLDS = {
    "missing_await": 0.24,
    "double_equals": 0.32,
    "nullable_access": 0.28,
    "variable_shadowing": 0.35,
    "off_by_one_loop": 0.3,
    "no_error_handling": 0.24,
    "array_mutation": 0.32,
    "var_usage": 0.3,
    "console_log_left": 0.3,
    "empty_catch": 0.28,
    "hardcoded_secret": 0.32,
    "insecure_randomness": 0.32,
    "dangerous_eval": 0.32,
    "dangerous_shell_exec": 0.32,
    "sql_string_interpolation": 0.32,
    "parameter_mutation": 0.35,
    "broad_exception": 0.28,
    "duplicate_branch": 0.34,
    "missing_default_switch": 0.3,
    "unsafe_json_parse": 0.3,
}

SIGNAL_CONFIDENCE_FLOORS = {
    "missing_await": 0.58,
    "double_equals": 0.78,
    "nullable_access": 0.58,
    "off_by_one_loop": 0.82,
    "no_error_handling": 0.54,
    "array_mutation": 0.72,
    "var_usage": 0.9,
    "console_log_left": 0.9,
    "empty_catch": 0.8,
    "hardcoded_secret": 0.88,
    "insecure_randomness": 0.84,
    "dangerous_eval": 0.94,
    "dangerous_shell_exec": 0.82,
    "sql_string_interpolation": 0.84,
    "broad_exception": 0.78,
    "missing_default_switch": 0.72,
    "unsafe_json_parse": 0.84,
}

STRONG_SIGNAL_CATEGORIES = {
    "array_mutation",
    "double_equals",
    "off_by_one_loop",
    "var_usage",
    "console_log_left",
    "empty_catch",
    "hardcoded_secret",
    "insecure_randomness",
    "dangerous_eval",
    "dangerous_shell_exec",
    "sql_string_interpolation",
    "broad_exception",
    "missing_default_switch",
    "unsafe_json_parse",
}

SIGNAL_REQUIRED_CATEGORIES = STRONG_SIGNAL_CATEGORIES.union({
    "missing_await",
    "no_error_handling",
    "nullable_access",
    "duplicate_branch",
})

CALL_NAME_BLOCKLIST = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "function",
    "return",
    "class",
    "await",
    "new",
}

# Synthetic Seed Data representing common mistakes and their corrections for training
SYNTHETIC_DATA = [
    # var_usage
    {
        "code": "var count = 10;\nvar name = 'rookie';",
        "language": "javascript",
        "mistakes": [{"name": "var_usage", "line": 1}, {"name": "var_usage", "line": 2}],
        "corrected": "let count = 10;\nlet name = 'rookie';"
    },
    {
        "code": "var x = 5;\nconsole.log(x);",
        "language": "javascript",
        "mistakes": [{"name": "var_usage", "line": 1}, {"name": "console_log_left", "line": 2}],
        "corrected": "let x = 5;\n// console.log(x);"
    },
    # double_equals
    {
        "code": "if (a == b) {\n    return true;\n}",
        "language": "javascript",
        "mistakes": [{"name": "double_equals", "line": 1}],
        "corrected": "if (a === b) {\n    return true;\n}"
    },
    {
        "code": "if (val != null) {\n    doSomething();\n}",
        "language": "javascript",
        "mistakes": [{"name": "double_equals", "line": 1}],
        "corrected": "if (val !== null) {\n    doSomething();\n}"
    },
    # console_log_left
    {
        "code": "console.log('entering function');\nconst a = 1;",
        "language": "javascript",
        "mistakes": [{"name": "console_log_left", "line": 1}],
        "corrected": "// console.log('entering function');\nconst a = 1;"
    },
    # empty_catch
    {
        "code": "try {\n    risky();\n} catch (err) {\n    // TODO\n}",
        "language": "javascript",
        "mistakes": [{"name": "empty_catch", "line": 3}],
        "corrected": "try {\n    risky();\n} catch (err) {\n    console.error(err);\n}"
    },
    {
        "code": "try:\n    risky()\nexcept:\n    pass",
        "language": "python",
        "mistakes": [{"name": "empty_catch", "line": 3}, {"name": "broad_exception", "line": 3}],
        "corrected": "try:\n    risky()\nexcept Exception as error:\n    print(f'Error occurred: {error}')"
    },
    # missing_await
    {
        "code": "async function test() {\n    fetchData();\n}",
        "language": "javascript",
        "mistakes": [{"name": "missing_await", "line": 2}],
        "corrected": "async function test() {\n    await fetchData();\n}"
    },
    {
        "code": "async function run() {\n    const res = getResponse();\n}",
        "language": "javascript",
        "mistakes": [{"name": "missing_await", "line": 2}],
        "corrected": "async function run() {\n    const res = await getResponse();\n}"
    },
    # unsafe_json_parse
    {
        "code": "const parsed = JSON.parse(inputData);",
        "language": "javascript",
        "mistakes": [{"name": "unsafe_json_parse", "line": 1}],
        "corrected": "let parsed; try { parsed = JSON.parse(inputData); } catch (e) { parsed = null; }"
    },
    # insecure_randomness
    {
        "code": "const rand = Math.random();",
        "language": "javascript",
        "mistakes": [{"name": "insecure_randomness", "line": 1}],
        "corrected": "const rand = crypto.getRandomValues(new Uint32Array(1))[0] / 4294967296;"
    },
    {
        "code": "import random\ntoken = random.random()",
        "language": "python",
        "mistakes": [{"name": "insecure_randomness", "line": 2}],
        "corrected": "import secrets\ntoken = secrets.token_hex(16)"
    },
    # sql_string_interpolation
    {
        "code": "const sql = `SELECT * FROM users WHERE id = ${id}`;",
        "language": "javascript",
        "mistakes": [{"name": "sql_string_interpolation", "line": 1}],
        "corrected": "const sql = 'SELECT * FROM users WHERE id = ?'; // Use parameterized values: [id]"
    },
    # dangerous_eval
    {
        "code": "const res = eval(codeString);",
        "language": "javascript",
        "mistakes": [{"name": "dangerous_eval", "line": 1}],
        "corrected": "const res = new Function('return ' + codeString)(); // WARNING: eval replaced"
    },
    # dangerous_shell_exec
    {
        "code": "exec('rm -rf ' + path);",
        "language": "javascript",
        "mistakes": [{"name": "dangerous_shell_exec", "line": 1}],
        "corrected": "execFile('rm', ['-rf', path]);"
    },
    # off_by_one_loop
    {
        "code": "for (let i = 0; i <= arr.length; i++) {\n    console.log(arr[i]);\n}",
        "language": "javascript",
        "mistakes": [{"name": "off_by_one_loop", "line": 1}],
        "corrected": "for (let i = 0; i < arr.length; i++) {\n    console.log(arr[i]);\n}"
    },
    {
        "code": "for i in range(len(items) + 1):\n    print(items[i])",
        "language": "python",
        "mistakes": [{"name": "off_by_one_loop", "line": 1}],
        "corrected": "for i in range(len(items)):\n    print(items[i])"
    },
    # no_error_handling
    {
        "code": "async function load() {\n    const r = await fetch('/api');\n}",
        "language": "javascript",
        "mistakes": [{"name": "no_error_handling", "line": 2}],
        "corrected": "async function load() {\n    try {\n        const r = await fetch('/api');\n    } catch (error) {\n        console.error(error);\n    }\n}"
    },
    # nullable_access
    {
        "code": "const title = user.profile.name;",
        "language": "javascript",
        "mistakes": [{"name": "nullable_access", "line": 1}],
        "corrected": "const title = user?.profile?.name;"
    },
    {
        "code": "name = user.name.strip()",
        "language": "python",
        "mistakes": [{"name": "nullable_access", "line": 1}],
        "corrected": "name = user.name.strip() if user and user.name else None"
    },
    # hardcoded_secret
    {
        "code": "const API_KEY = 'sk_live_abcdef12345';",
        "language": "javascript",
        "mistakes": [{"name": "hardcoded_secret", "line": 1}],
        "corrected": "const API_KEY = process.env.API_KEY;"
    },
    # duplicate_branch
    {
        "code": "if (x === 1) {\n    doA();\n} else if (x === 1) {\n    doB();\n}",
        "language": "javascript",
        "mistakes": [{"name": "duplicate_branch", "line": 3}],
        "corrected": "if (x === 1) {\n    doA();\n} else {\n    doB();\n}"
    },
    # missing_default_switch
    {
        "code": "switch (status) {\n    case 'ok': return 1;\n}",
        "language": "javascript",
        "mistakes": [{"name": "missing_default_switch", "line": 1}],
        "corrected": "switch (status) {\n    case 'ok': return 1;\n    default: throw new Error('Unknown status: ' + status);\n}"
    }
]

class MLEngine:
    def __init__(self):
        self.vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(2, 5),
            min_df=1,
            lowercase=False,
            sublinear_tf=True
        )
        self.classifiers = {
            cat: LogisticRegression(
                max_iter=1000,
                C=4.0,
                class_weight="balanced",
                solver="liblinear",
                random_state=42
            )
            for cat in MISTAKE_CATEGORIES
        }
        self.thresholds = {
            cat: CATEGORY_BASE_THRESHOLDS.get(cat, 0.35)
            for cat in MISTAKE_CATEGORIES
        }
        self.is_trained = False
        self.training_stats = {}

    def _normalize_line(self, line):
        normalized = line.rstrip()
        normalized = re.sub(r'//.*', ' //comment ', normalized)
        normalized = re.sub(r'#.*', ' #comment ', normalized)
        normalized = re.sub(r'"[^"\n]*"', '<str>', normalized)
        normalized = re.sub(r"'[^'\n]*'", '<str>', normalized)
        normalized = re.sub(r'`[^`\n]*`', '<template>', normalized)
        normalized = re.sub(r'\b\d+\b', '<num>', normalized)
        normalized = re.sub(r'\s+', ' ', normalized).strip().lower()
        return normalized

    def _nearest_non_empty(self, lines, line_index, step):
        idx = line_index + step
        while 0 <= idx < len(lines):
            if lines[idx].strip():
                return lines[idx]
            idx += step
        return ""

    def _scan_unclosed_delimiters(self, code, language):
        stack = []
        unclosed = []  # List of dicts representing unclosed delimiters with their insertion positions
        in_string = None
        escape_next = False
        in_block_comment = False

        idx = 0
        while idx < len(code):
            char = code[idx]
            next_char = code[idx + 1] if idx + 1 < len(code) else ""

            # Handle block comments
            if in_block_comment:
                if char == "*" and next_char == "/":
                    in_block_comment = False
                    idx += 2
                    continue
                idx += 1
                continue

            # Handle strings
            if in_string is not None:
                if escape_next:
                    escape_next = False
                elif char == "\\":
                    escape_next = True
                elif char == in_string:
                    in_string = None
                idx += 1
                continue

            # Handle language-specific comments
            if language in {"javascript", "typescript"}:
                if char == "/" and next_char == "/":
                    # skip to end of line
                    while idx < len(code) and code[idx] != "\n":
                        idx += 1
                    continue
                if char == "/" and next_char == "*":
                    in_block_comment = True
                    idx += 2
                    continue
            elif language == "python" and char == "#":
                # skip to end of line
                while idx < len(code) and code[idx] != "\n":
                    idx += 1
                continue

            # Handle quotes
            if char in {'"', "'", "`"}:
                in_string = char
                idx += 1
                continue

            # Handle openers
            if char in DELIMITER_PAIRS:
                # Find indentation of the current line
                line_start = idx
                while line_start > 0 and code[line_start - 1] != "\n":
                    line_start -= 1
                line_content = code[line_start:idx+1]
                indent = len(line_content) - len(line_content.lstrip())
                
                # Count lines
                line_num = code[:idx].count("\n") + 1

                stack.append({
                    "char": char,
                    "line": line_num,
                    "indent": indent,
                    "idx": idx
                })
            
            # Handle closers
            elif char in DELIMITER_PAIRS.values():
                match_idx = -1
                for k in range(len(stack) - 1, -1, -1):
                    if DELIMITER_PAIRS[stack[k]["char"]] == char:
                        match_idx = k
                        break
                
                if match_idx != -1:
                    # Pop all openers above match_idx as unclosed, to be inserted right before the current index `idx`
                    for k in range(len(stack) - 1, match_idx, -1):
                        item = stack[k]
                        item["insert_at"] = idx
                        unclosed.append(item)
                    stack = stack[:match_idx]
                else:
                    # Extra closer. Ignore or handle later.
                    pass

            idx += 1

        # Delimiters remaining on stack at end of file are unclosed
        # Traverse in reverse to close innermost delimiters first
        for item in reversed(stack):
            item["insert_at"] = len(code)
            unclosed.append(item)

        lines = code.split("\n")

        # 1. Missing JS/TS parentheses check
        if language in {"javascript", "typescript"}:
            for line_idx, line in enumerate(lines):
                match = re.match(r'^(\s*)(if|while|for|switch)\b', line)
                if match:
                    indent_str = match.group(1)
                    keyword = match.group(2)
                    rest = line[match.end(2):]
                    
                    rest_no_comment = re.sub(r'//.*', '', rest).strip()
                    rest_no_comment = re.sub(r'/\*.*?\*/', '', rest_no_comment).strip()
                    
                    if rest_no_comment and not rest_no_comment.startswith('('):
                        # Find spacing after keyword
                        space_len = len(rest) - len(rest.lstrip())
                        
                        # We are missing the opening parenthesis!
                        # Index to insert ( at: right before the condition expression (after keyword spaces)
                        line_start_char_idx = sum(len(l) + 1 for l in lines[:line_idx])
                        open_paren_idx = line_start_char_idx + match.end(2) + space_len
                        
                        # Find closing parenthesis insert index
                        brace_pos = line.find('{')
                        if brace_pos != -1:
                            condition_text_end = len(line[:brace_pos].rstrip())
                        else:
                            comment_start = -1
                            for c_indicator in ['//', '/*']:
                                c_pos = line.find(c_indicator)
                                if c_pos != -1:
                                    if comment_start == -1 or c_pos < comment_start:
                                        comment_start = c_pos
                            if comment_start != -1:
                                condition_text_end = len(line[:comment_start].rstrip())
                            else:
                                condition_text_end = len(line.rstrip())
                        
                        close_paren_idx = line_start_char_idx + condition_text_end
                        
                        unclosed.append({
                            "char": "(_missing",
                            "line": line_idx + 1,
                            "indent": len(indent_str),
                            "idx": open_paren_idx,
                            "insert_at": open_paren_idx
                        })
                        unclosed.append({
                            "char": ")_missing",
                            "line": line_idx + 1,
                            "indent": len(indent_str),
                            "idx": close_paren_idx,
                            "insert_at": close_paren_idx
                        })
                    elif rest_no_comment.startswith('('):
                        # Count parentheses on this line (excluding comments/strings)
                        rest_no_str_comment = re.sub(r'"[^"]*"|\'[^\']*\'|`[^`]*`|//.*', '', rest)
                        open_cnt = rest_no_str_comment.count('(')
                        close_cnt = rest_no_str_comment.count(')')
                        if open_cnt > close_cnt:
                            diff = open_cnt - close_cnt
                            line_start_char_idx = sum(len(l) + 1 for l in lines[:line_idx])
                            
                            # Find closing parenthesis insert index
                            brace_pos = line.find('{')
                            if brace_pos != -1:
                                condition_text_end = len(line[:brace_pos].rstrip())
                            else:
                                comment_start = -1
                                for c_indicator in ['//', '/*']:
                                    c_pos = line.find(c_indicator)
                                    if c_pos != -1:
                                        if comment_start == -1 or c_pos < comment_start:
                                            comment_start = c_pos
                                if comment_start != -1:
                                    condition_text_end = len(line[:comment_start].rstrip())
                                else:
                                    condition_text_end = len(line.rstrip())
                            
                            close_paren_idx = line_start_char_idx + condition_text_end
                            for _ in range(diff):
                                unclosed.append({
                                    "char": ")_missing",
                                    "line": line_idx + 1,
                                    "indent": len(indent_str),
                                    "idx": close_paren_idx,
                                    "insert_at": close_paren_idx
                                })

        # 2. Missing Python colons and indentation check
        if language == "python":
            # Check for missing colons
            missing_colon_lines = set()
            for line_idx, line in enumerate(lines):
                stripped = line.strip()
                # Remove comments
                stripped = re.sub(r'#.*', '', stripped).strip()
                if not stripped:
                    continue
                
                block_start_keywords = r'^(def|class|if|elif|else|for|while|try|except|finally|with)\b'
                if re.match(block_start_keywords, stripped):
                    # Analyze the end of the signature (excluding trailing colon if present)
                    has_colon = stripped.endswith(':')
                    sig_part = stripped[:-1].strip() if has_colon else stripped
                    
                    if sig_part:
                        last_char = sig_part[-1]
                        # Allowed characters that can validly end a signature before colon
                        is_valid_end = bool(re.match(r"[A-Za-z0-9_)\]}\"']", last_char))
                        
                        if not is_valid_end:
                            line_end_idx = sum(len(l) + 1 for l in lines[:line_idx]) + len(lines[line_idx].rstrip())
                            unclosed.append({
                                "char": "replace_to_colon_with_colon" if has_colon else "replace_to_colon",
                                "line": line_idx + 1,
                                "indent": len(line) - len(line.lstrip()),
                                "idx": line_end_idx,
                                "insert_at": line_end_idx
                            })
                            missing_colon_lines.add(line_idx)
                        elif not has_colon:
                            # Ends validly but is missing colon
                            open_parens = stripped.count('(') - stripped.count(')')
                            open_brackets = stripped.count('[') - stripped.count(']')
                            open_braces = stripped.count('{') - stripped.count('}')
                            if open_parens == 0 and open_brackets == 0 and open_braces == 0:
                                line_end_idx = sum(len(l) + 1 for l in lines[:line_idx]) + len(lines[line_idx].rstrip())
                                unclosed.append({
                                    "char": ":_missing",
                                    "line": line_idx + 1,
                                    "indent": len(line) - len(line.lstrip()),
                                    "idx": line_end_idx,
                                    "insert_at": line_end_idx
                                })
                                missing_colon_lines.add(line_idx)

            # Check for missing indentation after colons
            # Determine indentation increment style
            has_tabs = any('\t' in l[:len(l)-len(l.lstrip())] for l in lines)
            increment = "\t" if has_tabs else "    "

            for line_idx, line in enumerate(lines):
                stripped = line.strip()
                stripped = re.sub(r'#.*', '', stripped).strip()
                if not stripped:
                    continue
                
                # If line ends with ':' or we determined it is missing a colon
                if stripped.endswith(':') or line_idx in missing_colon_lines:
                    # Find the next non-empty code line
                    next_line_idx = line_idx + 1
                    while next_line_idx < len(lines):
                        stripped_next = lines[next_line_idx].strip()
                        if stripped_next and not stripped_next.startswith('#'):
                            break
                        next_line_idx += 1
                    
                    if next_line_idx < len(lines):
                        next_line = lines[next_line_idx]
                        current_indent_str = line[:len(line) - len(line.lstrip())]
                        next_indent_str = next_line[:len(next_line) - len(next_line.lstrip())]
                        
                        if len(next_indent_str) <= len(current_indent_str):
                            required_indent = current_indent_str + increment
                            if required_indent.startswith(next_indent_str):
                                indent_to_add = required_indent[len(next_indent_str):]
                            else:
                                indent_to_add = required_indent
                            
                            next_line_start_idx = sum(len(l) + 1 for l in lines[:next_line_idx])
                            unclosed.append({
                                "char": "indent_missing",
                                "line": next_line_idx + 1,
                                "indent": len(current_indent_str),
                                "idx": next_line_start_idx,
                                "insert_at": next_line_start_idx,
                                "indent_to_add": indent_to_add
                            })

        return unclosed

    def _repair_unbalanced_structure(self, code, language):
        unclosed_delimiters = self._scan_unclosed_delimiters(code, language)
        if not unclosed_delimiters:
            return code, []

        insertions = {}
        for item in unclosed_delimiters:
            if item["char"] == ":_missing":
                closer = ":"
                replace_len = 0
            elif item["char"] == "replace_to_colon":
                closer = ":"
                replace_len = 1
            elif item["char"] == "replace_to_colon_with_colon":
                closer = ":"
                replace_len = 2
            elif item["char"] == "(_missing":
                closer = "("
                replace_len = 0
            elif item["char"] == ")_missing":
                closer = ")"
                replace_len = 0
            elif item["char"] == "indent_missing":
                closer = item["indent_to_add"]
                replace_len = 0
            else:
                closer = DELIMITER_PAIRS[item["char"]]
                replace_len = 0
            insert_at = item["insert_at"]
            insertions.setdefault(insert_at, []).append((closer, replace_len, item))

        # Now we apply the insertions from right to left (descending order of insert_at)
        repaired_code = code
        
        for insert_at in sorted(insertions.keys(), reverse=True):
            closers_str = ""
            total_replace_len = 0
            for closer, replace_len, item in insertions[insert_at]:
                if insert_at == len(code) and closer == "}" and language in {"javascript", "typescript"}:
                    # Append block closer on a new line with matching indentation
                    if closers_str:
                        if not closers_str.endswith("\n"):
                            closers_str += "\n"
                    elif repaired_code and not repaired_code.endswith("\n"):
                        closers_str += "\n"
                    closers_str += (" " * item["indent"]) + closer + "\n"
                else:
                    closers_str += closer
                total_replace_len = max(total_replace_len, replace_len)
            
            repaired_code = repaired_code[:insert_at - total_replace_len] + closers_str + repaired_code[insert_at:]

        last_unclosed = unclosed_delimiters[-1]
        repair_prediction = {
            "line": last_unclosed["line"],
            "name": "unbalanced_structure",
            "confidence": 0.99,
            "details": {
                "missing_closers": [
                    (":" if item["char"] == ":_missing" or item["char"] == "replace_to_colon" or item["char"] == "replace_to_colon_with_colon" else
                     "(" if item["char"] == "(_missing" else
                     ")" if item["char"] == ")_missing" else
                     "indentation" if item["char"] == "indent_missing" else
                     DELIMITER_PAIRS[item["char"]])
                    for item in reversed(unclosed_delimiters)
                ],
                "repair_kind": "append_missing_delimiters",
            },
        }

        return repaired_code, [repair_prediction]

    def _get_signal_categories(self, lines, line_index, language):
        line = lines[line_index]
        stripped = line.strip()
        if not stripped:
            return set()

        prev_line = self._nearest_non_empty(lines, line_index, -1)
        next_line = self._nearest_non_empty(lines, line_index, 1)
        next_stripped = next_line.strip()
        signal_categories = set()

        if re.search(r'\bvar\b', stripped):
            signal_categories.add("var_usage")

        if re.search(r'(?<![=!])==(?!=)|(?<![=!])!=(?!=)', stripped):
            signal_categories.add("double_equals")

        if re.search(r'\bconsole\.(log|warn|info|debug|error)\s*\(', stripped):
            signal_categories.add("console_log_left")

        if re.search(r'for\s*\(.*<=\s*[A-Za-z0-9_$.]+\.(length|size)', stripped):
            signal_categories.add("off_by_one_loop")
        if re.search(r'range\s*\(\s*len\s*\(([^)]+)\)\s*\+\s*1\s*\)', stripped):
            signal_categories.add("off_by_one_loop")

        if re.search(r'\bJSON\.parse\s*\(', stripped):
            signal_categories.add("unsafe_json_parse")

        if re.search(r'\bMath\.random\s*\(', stripped) or re.search(r'\brandom\.random\s*\(', stripped):
            signal_categories.add("insecure_randomness")

        if re.search(r'\beval\s*\(', stripped):
            signal_categories.add("dangerous_eval")

        if re.search(r'\bexec\s*\(', stripped):
            signal_categories.add("dangerous_shell_exec")

        if (
            ("${" in stripped or ("f'" in stripped or 'f"' in stripped))
            and re.search(r'\b(select|insert|update|delete)\b', stripped, flags=re.IGNORECASE)
        ):
            signal_categories.add("sql_string_interpolation")

        if re.search(r'\b(api[_-]?key|secret|token|password)\b', stripped, flags=re.IGNORECASE) and re.search(r'=\s*[\'"].+[\'"]', stripped):
            signal_categories.add("hardcoded_secret")

        if re.search(r'\.(push|pop|shift|unshift|splice|sort|reverse)\s*\(', stripped):
            signal_categories.add("array_mutation")

        if language == "python":
            if re.search(r'^\s*except\s*:', stripped) or re.search(r'^\s*except\s+Exception\s*:', stripped):
                signal_categories.add("broad_exception")
            if re.search(r'^\s*except\b', stripped) and (next_stripped == "pass" or next_stripped.startswith("#")):
                signal_categories.add("empty_catch")
        else:
            if re.search(r'\bcatch\b', stripped):
                if re.search(r'catch\s*(\([^)]*\))?\s*\{\s*\}', stripped):
                    signal_categories.add("empty_catch")
                elif next_stripped in {"}", "/*", "*/"} or next_stripped.startswith("//") or next_stripped.startswith("/*"):
                    signal_categories.add("empty_catch")

        if language in {"javascript", "typescript"}:
            window_text = "\n".join(lines[max(0, line_index - 4):line_index + 1])
            async_context = bool(re.search(r'\basync\b', window_text))
            is_definition_line = bool(
                re.search(r'\bfunction\b', stripped)
                or re.search(r'^\s*(if|for|while|switch|catch|class)\b', stripped)
            )
            call_match = None if is_definition_line else re.search(
                r'(?:=\s*|return\s+)?([A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)?)\s*\(',
                stripped
            )
            if async_context and "await " not in stripped and call_match:
                callee = call_match.group(1)
                callee_root = callee.split(".")[0]
                if (
                    callee_root not in CALL_NAME_BLOCKLIST
                    and (
                        re.search(r'(fetch|get|load|request|save|query|send|json)$', callee, flags=re.IGNORECASE)
                        or "fetch(" in stripped
                        or ".json(" in stripped
                    )
                ):
                    signal_categories.add("missing_await")
                    recent_context = "\n".join(lines[max(0, line_index - 3):line_index + 1])
                    if "try" not in recent_context and ".catch(" not in stripped:
                        signal_categories.add("no_error_handling")

        if language in {"javascript", "typescript"}:
            if "?." not in stripped and re.search(r'\b[A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*){2,}', stripped):
                signal_categories.add("nullable_access")
            if re.search(r'\bswitch\s*\(', stripped):
                block_preview = "\n".join(lines[line_index:min(len(lines), line_index + 8)])
                if "default:" not in block_preview:
                    signal_categories.add("missing_default_switch")
        elif language == "python":
            if re.search(r'\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*){2,}', stripped):
                signal_categories.add("nullable_access")

        if prev_line and stripped.startswith("else if"):
            left_condition = re.search(r'if\s*\((.+)\)', prev_line)
            right_condition = re.search(r'if\s*\((.+)\)', stripped)
            if left_condition and right_condition and left_condition.group(1) == right_condition.group(1):
                signal_categories.add("duplicate_branch")

        return signal_categories

    def extract_line_features(self, lines, line_index, language):
        line = lines[line_index]
        prev_line = self._nearest_non_empty(lines, line_index, -1)
        next_line = self._nearest_non_empty(lines, line_index, 1)
        signal_categories = sorted(self._get_signal_categories(lines, line_index, language))
        indent = len(line) - len(line.lstrip())
        window_lines = lines[max(0, line_index - 1):min(len(lines), line_index + 2)]

        feature_parts = [
            f"lang={language}",
            f"indent={indent}",
            f"raw={line.rstrip()}",
            f"norm={self._normalize_line(line)}",
            f"window={self._normalize_line(' '.join(window_lines))}",
        ]

        if prev_line:
            feature_parts.extend([
                f"prev={prev_line.rstrip()}",
                f"prev_norm={self._normalize_line(prev_line)}",
            ])
        if next_line:
            feature_parts.extend([
                f"next={next_line.rstrip()}",
                f"next_norm={self._normalize_line(next_line)}",
            ])
        if not line.strip():
            feature_parts.append("line_blank")
        if line.lstrip().startswith(("//", "#", "/*", "*")):
            feature_parts.append("line_comment")

        feature_parts.extend(f"signal={signal}" for signal in signal_categories)
        return "\n".join(feature_parts)

    def prepare_dataset(self, db_path=None):
        X = []
        Y = {cat: [] for cat in MISTAKE_CATEGORIES}

        for item in SYNTHETIC_DATA:
            lines = item["code"].split("\n")
            lang = item["language"]
            mistake_map = {}
            for mistake in item["mistakes"]:
                line_number = int(mistake["line"])
                mistake_map.setdefault(line_number, set()).add(mistake["name"])

            for idx, _line in enumerate(lines):
                line_num = idx + 1
                features = self.extract_line_features(lines, idx, lang)
                X.append(features)
                active_mistakes = mistake_map.get(line_num, set())
                for cat in MISTAKE_CATEGORIES:
                    Y[cat].append(1 if cat in active_mistakes else 0)

        if db_path and os.path.exists(db_path):
            try:
                conn = sqlite3.connect(db_path)
                cursor = conn.cursor()
                cursor.execute("SELECT code, language, results FROM snippets")
                rows = cursor.fetchall()
                for code, lang, results_json in rows:
                    try:
                        results = json.loads(results_json)
                        mistakes = results.get("mistakes", [])
                        lines = code.split("\n")
                        mistake_map = {}
                        for mistake in mistakes:
                            line_number = int(mistake.get("line", 0))
                            if line_number <= 0:
                                continue
                            mistake_map.setdefault(line_number, set()).add(mistake.get("name"))

                        for idx, _line in enumerate(lines):
                            line_num = idx + 1
                            features = self.extract_line_features(lines, idx, lang)
                            X.append(features)
                            active_mistakes = mistake_map.get(line_num, set())
                            for cat in MISTAKE_CATEGORIES:
                                Y[cat].append(1 if cat in active_mistakes else 0)
                    except Exception as e:
                        print(f"Skipping database snippet due to parse error: {e}", file=sys.stderr)

                cursor.execute("SELECT analysis_id, finding_id, status FROM finding_feedback")
                feedback_rows = cursor.fetchall()
                print(f"Loaded feedback entries: {len(feedback_rows)}", file=sys.stderr)
                conn.close()
            except Exception as e:
                print(f"Database read failed: {e}", file=sys.stderr)

        return X, Y

    def train(self, db_path=None):
        X, Y = self.prepare_dataset(db_path)
        if len(X) == 0:
            return {"status": "error", "message": "No training samples found."}

        self.vectorizer.fit(X)
        X_vec = self.vectorizer.transform(X)

        accuracies = {}
        f1_scores = {}
        positive_counts = {}
        thresholds = {}

        for cat in MISTAKE_CATEGORIES:
            y_arr = np.array(Y[cat], dtype=int)
            positive_counts[cat] = int(y_arr.sum())
            base_threshold = CATEGORY_BASE_THRESHOLDS.get(cat, 0.35)

            if len(np.unique(y_arr)) < 2:
                self.classifiers[cat] = None
                accuracies[cat] = 1.0
                f1_scores[cat] = 0.0
                thresholds[cat] = base_threshold
                continue

            self.classifiers[cat].fit(X_vec, y_arr)
            probs = self.classifiers[cat].predict_proba(X_vec)[:, 1]

            best_threshold = base_threshold
            best_f1 = -1.0
            threshold_candidates = np.linspace(max(0.16, base_threshold - 0.12), min(0.6, base_threshold + 0.12), 9)
            for candidate in threshold_candidates:
                preds = (probs >= candidate).astype(int)
                candidate_f1 = f1_score(y_arr, preds, zero_division=0)
                if candidate_f1 > best_f1:
                    best_f1 = candidate_f1
                    best_threshold = float(candidate)

            thresholds[cat] = best_threshold
            accuracies[cat] = float(self.classifiers[cat].score(X_vec, y_arr))
            f1_scores[cat] = float(best_f1)

        self.thresholds = thresholds
        self.is_trained = True
        self.training_stats = {
            "model_version": MODEL_VERSION,
            "samples_count": len(X),
            "positive_counts": positive_counts,
            "thresholds": thresholds,
            "accuracies": accuracies,
            "f1_scores": f1_scores,
            "average_accuracy": float(np.mean(list(accuracies.values()))),
        }
        return {"status": "success", "stats": self.training_stats}

    def save(self, model_path=DEFAULT_MODEL_PATH):
        os.makedirs(os.path.dirname(model_path), exist_ok=True)
        with open(model_path, "wb") as f:
            pickle.dump({
                "model_version": MODEL_VERSION,
                "vectorizer": self.vectorizer,
                "classifiers": self.classifiers,
                "thresholds": self.thresholds,
                "is_trained": self.is_trained,
                "training_stats": self.training_stats
            }, f)
        if self.training_stats:
            self.training_stats["timestamp"] = float(os.path.getmtime(model_path))

    def load(self, model_path=DEFAULT_MODEL_PATH):
        if not os.path.exists(model_path):
            return False
        try:
            with open(model_path, "rb") as f:
                data = pickle.load(f)
                if data.get("model_version") != MODEL_VERSION:
                    print(
                        f"Model version mismatch: found {data.get('model_version')}, expected {MODEL_VERSION}",
                        file=sys.stderr
                    )
                    return False
                if "thresholds" not in data:
                    print("Model artifact is missing thresholds; forcing retrain.", file=sys.stderr)
                    return False
                self.vectorizer = data["vectorizer"]
                self.classifiers = data["classifiers"]
                self.thresholds = data["thresholds"]
                self.is_trained = data["is_trained"]
                self.training_stats = data["training_stats"]
            return True
        except Exception as e:
            print(f"Error loading model: {e}", file=sys.stderr)
            return False

    def predict(self, code, language):
        if not self.is_trained:
            return {"status": "error", "message": "Model not trained yet."}

        lines = code.split("\n")
        predictions = []

        for idx, line in enumerate(lines):
            if not line.strip():
                continue

            line_num = idx + 1
            features = self.extract_line_features(lines, idx, language)
            vec = self.vectorizer.transform([features])
            signal_categories = self._get_signal_categories(lines, idx, language)
            line_mistakes = []

            for cat in MISTAKE_CATEGORIES:
                clf = self.classifiers[cat]
                probability = float(clf.predict_proba(vec)[0][1]) if clf is not None else 0.0
                threshold = self.thresholds.get(cat, CATEGORY_BASE_THRESHOLDS.get(cat, 0.35))

                if cat in SIGNAL_REQUIRED_CATEGORIES and cat not in signal_categories:
                    continue

                if cat in signal_categories:
                    probability = max(probability, SIGNAL_CONFIDENCE_FLOORS.get(cat, 0.62))
                    if cat in STRONG_SIGNAL_CATEGORIES:
                        threshold = min(threshold, 0.22)
                    else:
                        threshold = min(threshold, 0.3)

                if probability >= threshold:
                    line_mistakes.append({
                        "name": cat,
                        "confidence": float(min(0.99, probability))
                    })

            seen = set()
            for mistake in sorted(line_mistakes, key=lambda item: item["confidence"], reverse=True):
                if mistake["name"] in seen:
                    continue
                predictions.append({
                    "line": line_num,
                    "name": mistake["name"],
                    "confidence": mistake["confidence"]
                })
                seen.add(mistake["name"])
                if len(seen) >= 2:
                    break

        function_scoped_categories = {"no_error_handling", "missing_default_switch"}
        scoped_predictions = {}
        filtered_predictions = []
        for prediction in predictions:
            if prediction["name"] in function_scoped_categories:
                existing = scoped_predictions.get(prediction["name"])
                if existing is None or prediction["confidence"] > existing["confidence"]:
                    scoped_predictions[prediction["name"]] = prediction
            else:
                filtered_predictions.append(prediction)

        filtered_predictions.extend(scoped_predictions.values())
        predictions = sorted(filtered_predictions, key=lambda item: (item["line"], item["name"]))

        corrected_code, structural_predictions = self.auto_correct(code, predictions, language)
        predictions.extend(structural_predictions)
        predictions = sorted(predictions, key=lambda item: (item["line"], item["name"]))

        return {
            "status": "success",
            "predictions": predictions,
            "corrected_code": corrected_code
        }

    def auto_correct(self, code, predictions, language):
        lines = code.split("\n")
        corrected_lines = list(lines)
        correction_priority = {
            "var_usage": 10,
            "double_equals": 10,
            "off_by_one_loop": 12,
            "missing_await": 14,
            "unsafe_json_parse": 16,
            "insecure_randomness": 18,
            "broad_exception": 20,
            "empty_catch": 22,
            "hardcoded_secret": 24,
            "dangerous_eval": 26,
            "dangerous_shell_exec": 28,
            "console_log_left": 30,
            "sql_string_interpolation": 40,
            "no_error_handling": 42,
            "duplicate_branch": 44,
            "missing_default_switch": 46,
        }

        for pred in sorted(predictions, key=lambda p: (-p["line"], correction_priority.get(p["name"], 50))):
            line_idx = pred["line"] - 1
            if line_idx < 0 or line_idx >= len(corrected_lines):
                continue

            orig_line = corrected_lines[line_idx]
            mistake_name = pred["name"]
            fixed_line = orig_line

            if mistake_name == "double_equals":
                fixed_line = re.sub(r'(?<![=!])==(?!=)', '===', orig_line)
                fixed_line = re.sub(r'(?<![=!])!=(?!=)', '!==', fixed_line)

            elif mistake_name == "var_usage":
                fixed_line = re.sub(r'\bvar\b', 'let', orig_line)

            elif mistake_name == "console_log_left":
                fixed_line = re.sub(r'(\bconsole\.(log|warn|info|debug|error)\b.*)', r'// \1', orig_line)

            elif mistake_name == "empty_catch":
                if language == "python":
                    if re.search(r'\bexcept\b', orig_line):
                        next_idx = line_idx + 1
                        if next_idx < len(corrected_lines):
                            next_line = corrected_lines[next_idx]
                            next_indent_match = re.match(r'^(\s*)', next_line)
                            next_indent = next_indent_match.group(1) if next_indent_match else '    '
                            if next_line.strip() == 'pass' or next_line.lstrip().startswith('#'):
                                corrected_lines[next_idx] = f"{next_indent}print('Exception occurred')"
                else:
                    if re.search(r'\bcatch\b', orig_line):
                        fixed_line = re.sub(r'catch\s*\(([^)]+)\)\s*\{\s*\}', r'catch (\1) { console.error(\1); }', orig_line)
                        fixed_line = re.sub(r'catch\s*\{\s*\}', 'catch (error) { console.error(error); }', fixed_line)
                        if fixed_line == orig_line:
                            next_idx = line_idx + 1
                            catch_match = re.search(r'catch\s*\(([^)]+)\)', orig_line)
                            error_name = catch_match.group(1).strip() if catch_match else 'error'
                            if next_idx < len(corrected_lines):
                                next_line = corrected_lines[next_idx]
                                next_indent_match = re.match(r'^(\s*)', next_line)
                                next_indent = next_indent_match.group(1) if next_indent_match else '  '
                                if next_line.strip() == '}' or next_line.lstrip().startswith('//') or next_line.lstrip().startswith('/*'):
                                    corrected_lines[next_idx] = f"{next_indent}console.error({error_name});"

            elif mistake_name == "insecure_randomness":
                if language == "python":
                    fixed_line = re.sub(r'\brandom\.random\(\)', 'secrets.SystemRandom().random()', orig_line)
                else:
                    fixed_line = re.sub(r'\bMath\.random\(\)', 'crypto.getRandomValues(new Uint32Array(1))[0] / 4294967296', orig_line)

            elif mistake_name == "unsafe_json_parse":
                fixed_line = re.sub(r'JSON\.parse\(([^)]+)\)', r'(() => { try { return JSON.parse(\1); } catch (e) { return null; } })()', orig_line)

            elif mistake_name == "sql_string_interpolation":
                if "`" in orig_line or "${" in orig_line:
                    fixed_line = orig_line + " // WARNING: SQL String interpolation detected. Use query parameters instead!"

            elif mistake_name == "dangerous_eval":
                fixed_line = re.sub(r'\beval\(([^)]+)\)', r'// WARNING: eval call removed for security: \g<0>', orig_line)

            elif mistake_name == "dangerous_shell_exec":
                fixed_line = re.sub(r'\bexec\(([^)]+)\)', r'// WARNING: insecure exec call replaced: spawn(\1)', orig_line)

            elif mistake_name == "off_by_one_loop":
                fixed_line = re.sub(r'<=\s*([a-zA-Z0-9_$.]+)\.length', r'< \1.length', orig_line)
                fixed_line = re.sub(r'range\s*\(\s*len\s*\(([^)]+)\)\s*\+\s*1\s*\)', r'range(len(\1))', fixed_line)

            elif mistake_name == "missing_await":
                if not re.search(r'\bawait\b', orig_line):
                    fixed_line = re.sub(r'=\s*([a-zA-Z0-9_$.]+)\s*\(', r'= await \1(', orig_line)
                    if fixed_line == orig_line:
                        fixed_line = re.sub(r'^(\s*)([a-zA-Z0-9_$.]+)\s*\(', r'\1await \2(', orig_line)

            elif mistake_name == "no_error_handling":
                if "TODO: Wrap this async operation in try/catch" not in orig_line:
                    fixed_line = orig_line + " // TODO: Wrap this async operation in try/catch for proper error handling"

            elif mistake_name == "broad_exception":
                fixed_line = re.sub(r'\bexcept\s*:', 'except Exception as error:', orig_line)
                fixed_line = re.sub(r'\bexcept\s+Exception\s*:', 'except Exception as error:', fixed_line)

            elif mistake_name == "duplicate_branch":
                fixed_line = orig_line + " // WARNING: Duplicate condition/branch. Please verify logic!"

            elif mistake_name == "missing_default_switch":
                fixed_line = orig_line + " // WARNING: Switch statement missing default branch"

            elif mistake_name == "hardcoded_secret":
                fixed_line = re.sub(
                    r'((api[_-]?key|secret|token|password)[A-Za-z0-9_]*)\s*=\s*[\'"].*[\'"]',
                    r'\1 = process.env.API_KEY',
                    orig_line,
                    flags=re.IGNORECASE
                )

            corrected_lines[line_idx] = fixed_line

        corrected_code = "\n".join(corrected_lines)
        corrected_code, structural_predictions = self._repair_unbalanced_structure(corrected_code, language)
        return corrected_code, structural_predictions

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python engine.py [train|predict|status] [arguments]")
        sys.exit(1)

    cmd = sys.argv[1]
    engine = MLEngine()

    if cmd == "status":
        exists = engine.load()
        if exists:
            print(json.dumps({
                "trained": True,
                "stats": engine.training_stats
            }))
        else:
            print(json.dumps({
                "trained": False,
                "message": "Model pickle file not found."
            }))

    elif cmd == "train":
        db_path = None
        for i in range(2, len(sys.argv)):
            if sys.argv[i].startswith("--db="):
                db_path = sys.argv[i].split("=")[1]
        
        # Load existing weights to preserve if already trained
        engine.load()
        result = engine.train(db_path)
        engine.save()
        print(json.dumps(result))

    elif cmd == "predict":
        code_input = ""
        lang_input = "javascript"
        
        # We can read from stdin if it's piped, or from arguments
        if "--stdin" in sys.argv:
            code_input = sys.stdin.read()
        
        for i in range(2, len(sys.argv)):
            if sys.argv[i].startswith("--code="):
                code_input = sys.argv[i].split("=")[1]
            elif sys.argv[i].startswith("--lang="):
                lang_input = sys.argv[i].split("=")[1]
        
        loaded = engine.load()
        if not loaded:
            # Automatic fallback training if model does not exist
            engine.train()
            engine.save()
            
        res = engine.predict(code_input, lang_input)
        print(json.dumps(res))

    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)
