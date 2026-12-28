import io
import json
from datetime import UTC, datetime

from PIL import Image, ImageDraw
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from screenshots.capture import (
    ErrorType,
    ScreenshotResult,
    classify_error,
    default_target_id,
    png_to_webp,
    safe_target_id,
    screenshot_filename,
)


def test_classify_timeout():
    assert classify_error(PlaywrightTimeoutError("Timeout 30000ms exceeded.")) == ErrorType.TIMEOUT


def test_classify_network_errors():
    cases = {
        "Page.goto: net::ERR_NAME_NOT_RESOLVED at http://nieistnieje.invalid/": ErrorType.DNS,
        "Page.goto: net::ERR_CONNECTION_REFUSED at http://127.0.0.1:1/": ErrorType.CONNECTION_REFUSED,
        "Page.goto: net::ERR_CERT_DATE_INVALID at https://expired.test/": ErrorType.TLS,
        "Page.goto: net::ERR_SSL_PROTOCOL_ERROR at https://x.test/": ErrorType.TLS,
        "Page.goto: net::ERR_CONNECTION_TIMED_OUT at http://10.0.0.1/": ErrorType.TIMEOUT,
        "Page.goto: net::ERR_ABORTED at http://x.test/": ErrorType.OTHER,
    }
    for message, expected in cases.items():
        assert classify_error(PlaywrightError(message)) == expected, message


def test_classify_other_exception():
    assert classify_error(OSError("No space left on device")) == ErrorType.OTHER


def test_safe_target_id_removes_path_characters():
    assert safe_target_id("../../etc/passwd") == "etc_passwd"
    assert safe_target_id("cel 1/ważny") == "cel_1_wa_ny"
    assert safe_target_id("...") == "cel"
    assert len(safe_target_id("a" * 500)) == 100


def test_default_target_id_uses_host_and_port():
    assert default_target_id("http://192.168.1.32:8000/t/5") == "192.168.1.32_8000"
    assert default_target_id("https://example.com/") == "example.com"


def test_screenshot_filename_in_utc():
    at = datetime(2026, 11, 4, 12, 30, 15, 123456, tzinfo=UTC)
    assert screenshot_filename("symulator", at) == "symulator_20261104T123015123456Z.webp"


def test_png_to_webp_is_lossless():
    # Gradient z drobnym "tekstem": kompresja stratna zmieniłaby tu piksele.
    source = Image.new("RGB", (320, 200))
    source.putdata([(x % 256, y % 256, (x * y) % 256) for y in range(200) for x in range(320)])
    ImageDraw.Draw(source).text((10, 10), "12 1050 1445 4567", fill="black")
    buffer = io.BytesIO()
    source.save(buffer, format="PNG")
    webp = png_to_webp(buffer.getvalue())
    with Image.open(io.BytesIO(webp)) as image:
        assert image.format == "WEBP"
        assert image.size == (320, 200)
        assert image.convert("RGB").tobytes() == source.tobytes()


def test_result_to_dict_is_json_serializable():
    result = ScreenshotResult(
        target_id="cel",
        url="http://x.test/",
        ok=False,
        captured_at=datetime(2026, 11, 4, tzinfo=UTC),
        error_type=ErrorType.DNS,
        error_message="net::ERR_NAME_NOT_RESOLVED",
    )
    data = json.loads(json.dumps(result.to_dict()))
    assert data["error_type"] == "dns"
    assert data["captured_at"] == "2026-11-04T00:00:00+00:00"
