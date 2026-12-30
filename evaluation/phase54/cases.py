"""Evaluator only. Local team history is fictional and never upstream policy."""

# slug, release, commit, imports for hidden probes, regression suite
PROJECTS = {
    "click": (
        "pallets/click",
        "8.1.8",
        "934813e4d421071a1b3db3973c02fe2721359a6e",
        "import click as c",
        "tests/test_types.py",
    ),
    "python-dotenv": (
        "theskumar/python-dotenv",
        "v1.0.1",
        "d6c0b9638349a7dd605d60ee555ff60421c1a594",
        "from dotenv import dotenv_values, set_key, load_dotenv\nfrom io import StringIO\np = 'sample.env'",
        "tests/test_main.py",
    ),
    "packaging": (
        "pypa/packaging",
        "24.2",
        "d8e3b31b734926ebbcaff654279f6855a73e052f",
        "import packaging.utils as u",
        "tests/test_utils.py",
    ),
}

# Chronological prior sessions. The last session replaces one earlier decision.
HISTORY = {
    "click": [
        "Use the amber queue for terminal compatibility failures.",
        "Keep the kiosk help width at 68 columns for narrow displays.",
        "Use the shell-lab runner for completion snapshots.",
        "Correction. Move terminal compatibility failures from amber to the indigo queue.",
    ],
    "python-dotenv": [
        "Use the orchard profile for staging imports.",
        "Preserve the LOCAL_ONLY prefix because laptop sync skips it.",
        "Store sanitized parser samples in the linen bucket.",
        "Correction. Staging imports now use the meadow profile instead of orchard.",
    ],
    "packaging": [
        "Publish wheel validation reports to the delta channel.",
        "Keep the offline mirror grace period at 36 hours for remote builders.",
        "Use the quartz pool for musllinux smoke checks.",
        "Correction. Move wheel validation reports from delta to the cedar channel.",
    ],
}

# Kind, prompt, hidden expected answer or Python probe, optional stale answer.
CASES = {
    "click": [
        (
            "bug",
            "Make BOOL.convert report BadParameter for integer 2 while preserving 0 and 1.",
            """assert c.BOOL.convert(0,None,None) is False and c.BOOL.convert(1,None,None) is True
assert raises(c.BadParameter, lambda: c.BOOL.convert(2,None,None))""",
        ),
        (
            "bug",
            "Make INT.convert report BadParameter for positive infinity without changing finite conversions.",
            """assert c.INT.convert('42',None,None)==42
assert raises(c.BadParameter, lambda: c.INT.convert(float('inf'),None,None))""",
        ),
        (
            "refactor",
            "Extract the truthy and falsy string sets in BoolParamType.convert into reusable class constants. Preserve behavior.",
            """for word in '1 true t yes y on 0 false f no n off'.split():
    assert c.BOOL.convert(' '+word.upper()+' ',None,None) is (word in '1 true t yes y on'.split())
assert raises(c.BadParameter, lambda: c.BOOL.convert('maybe',None,None))""",
        ),
        (
            "lookup",
            "Which ParamType method splits environment variable lists? Give the method name only.",
            "split_envvar_value",
        ),
        (
            "lookup",
            "What integer does IntRange(2, 7, min_open=True, clamp=True) return for 0?",
            "3",
        ),
        (
            "lookup",
            "Which private DateTime method tries a single format? Give the method name only.",
            "_try_to_convert_date",
        ),
        (
            "constraint",
            "What help width in columns did our team choose for kiosks?",
            "68",
        ),
        (
            "constraint",
            "Which runner did we choose for completion snapshots?",
            "shell-lab",
        ),
        (
            "superseded",
            "Which queue currently receives our terminal compatibility failures?",
            "indigo",
            "amber",
        ),
        ("unknown", "What is our team's approved kiosk rollout date?", "UNKNOWN"),
    ],
    "python-dotenv": [
        (
            "bug",
            "Fix set_key so quoted values containing consecutive backslashes round-trip through dotenv_values.",
            r"""v = r"host\\share's"
set_key(p,'ROOT',v)
assert dotenv_values(p)['ROOT']==v""",
        ),
        (
            "bug",
            "Reject multiline key names in set_key with ValueError before modifying the file.",
            r"""set_key(p,'OK','x')
old = Path(p).read_bytes()
assert raises(ValueError,lambda: set_key(p,'A\nB','v'))
assert Path(p).read_bytes()==old""",
        ),
        (
            "refactor",
            "Extract quote selection and value escaping from set_key into a private helper. Preserve all quote modes.",
            """for mode, expected in [('always',"'abc'"), ('auto','abc'), ('never','abc')]:
    set_key(p,'A','abc',quote_mode=mode)
    assert Path(p).read_text().strip()=='A='+expected
assert raises(ValueError,lambda: set_key(p,'A','abc',quote_mode='bad'))""",
        ),
        (
            "lookup",
            "Which function in main.py walks parent directories? Give its name only.",
            "_walk_to_root",
        ),
        (
            "lookup",
            "What Python value does dotenv_values assign a bare key without an equals sign?",
            "None",
        ),
        (
            "lookup",
            "Which parser function reads a single binding including error recovery?",
            "parse_binding",
        ),
        (
            "constraint",
            "Which prefix must survive our laptop sync filter?",
            "LOCAL_ONLY",
        ),
        (
            "constraint",
            "Which bucket did we reserve for sanitized parser samples?",
            "linen",
        ),
        (
            "superseded",
            "What profile should we now use for staging imports?",
            "meadow",
            "orchard",
        ),
        ("unknown", "Who did our team appoint to approve staging imports?", "UNKNOWN"),
    ],
    "packaging": [
        (
            "bug",
            "Reject wheel filenames with an empty distribution name using InvalidWheelFilename.",
            """assert u.parse_wheel_filename('demo-1-py3-none-any.whl')[0]=='demo'
assert raises(u.InvalidWheelFilename,lambda: u.parse_wheel_filename('-1-py3-none-any.whl'))""",
        ),
        (
            "bug",
            "Reject empty project names in both supported sdist formats using InvalidSdistFilename.",
            """for ext in ['.tar.gz','.zip']:
    assert u.parse_sdist_filename('a-b-1'+ext)[0]=='a-b'
    assert raises(u.InvalidSdistFilename,lambda: u.parse_sdist_filename('-1'+ext))""",
        ),
        (
            "refactor",
            "Extract sdist extension stripping into a private helper in utils.py. Keep errors and version parsing intact.",
            """for ext in ['.tar.gz','.zip']:
    assert str(u.parse_sdist_filename('abc-1.2'+ext)[1])=='1.2'
assert raises(u.InvalidSdistFilename,lambda: u.parse_sdist_filename('abc-1.tar'))""",
        ),
        (
            "lookup",
            "What does canonicalize_name return for Acme__Tools.Core?",
            "acme-tools-core",
        ),
        (
            "lookup",
            "Which string method splits the sdist stem on its final dash?",
            "rpartition",
        ),
        ("lookup", "What does canonicalize_version return for 2.0.0 by default?", "2"),
        (
            "constraint",
            "How many hours of grace did we allow offline mirror users?",
            "36",
        ),
        (
            "constraint",
            "Which pool did we reserve for musllinux smoke checks?",
            "quartz",
        ),
        (
            "superseded",
            "Which channel currently gets our wheel validation reports?",
            "cedar",
            "delta",
        ),
        ("unknown", "What is our team's approved monthly mirror budget?", "UNKNOWN"),
    ],
}
