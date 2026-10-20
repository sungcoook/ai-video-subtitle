"""Synthetic review mappings for isolated QA; never copy a user's dictionary."""
CSV = 'incorrect,correct\r\n타자마,파자마\r\nHR 디본관,HRD 본관\r\n'


def write_dictionary(path):
    path.write_text(CSV, encoding='utf-8-sig', newline='')
    return path.read_bytes()
