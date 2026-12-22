# WireSmith

Turn a browser capture into a typed API client.

Every website you use is already calling an API. WireSmith reads the traffic your browser captured, finds the real endpoints hiding inside it, and writes you a clean client you can call from your own code. No DevTools archaeology. No copying cURL commands by hand. No model guessing at shapes it never saw.

By Aryanmouli Cherupalli.

## How it works

1. Open any site in your browser and use it the way a person would. Search, click, submit a form.
2. Export the session as a HAR file from the Network tab in DevTools.
3. Run WireSmith on that file.
4. Get a typed Python client, a typed TypeScript client, an OpenAPI document, and a runnable example, all describing exactly what the site actually did.

## What WireSmith figures out for you

* Which requests are real API calls and which are static files, fonts, and images.
* That `/api/products/42` and `/api/products/77` are one endpoint with an id, not two endpoints.
* The shape of every request and response body, merged across every call it saw, so optional fields show up even when one response left them out.
* Query parameters and their types, path parameters, status codes, and how often each endpoint was called.
* Which fields look like secrets. Token, cookie, password, and session values are marked and never written into the generated bundle.

## Quick start

```bash
python3 -m wiresmith demo
python3 -m wiresmith inspect capture.har
python3 -m wiresmith generate capture.har --out my_client --title "My Site"
```

The demo needs no capture at all. It runs a built in sample shop session through the whole pipeline and writes the bundle so you can read real output in seconds.

## What you get

| File | What it is |
| --- | --- |
| `client.py` | Typed Python client, standard library only, one method per endpoint |
| `client.ts` | Typed TypeScript client built on `fetch`, same methods |
| `openapi.json` | OpenAPI 3 document describing every captured endpoint |
| `example_usage.py` | Runnable calls against the captured host |
| `README.md` | A short map of the endpoints that were found |

## Using the generated client

```python
from client import SiteClient

client = SiteClient("https://shop.example.com")
products = client.getProducts(page=1, limit=20)
one = client.getProductsById("42")
```

Pass your own headers for anything the site needs, such as an authorization header you obtained yourself. WireSmith never lifts credentials out of a capture for you.

## Design choices

WireSmith is deterministic. The same capture always produces the same client, byte for byte, because the shapes come from observed traffic rather than a model. That makes the output easy to diff, easy to review, and safe to regenerate when a site changes.

It also has zero third party dependencies. Python 3.10 or newer is the whole install story.

## Tests

```bash
python3 -m unittest discover -s tests
```

23 tests cover path templating, schema inference and merging, secret marking, endpoint clustering, both client generators, the OpenAPI output, and the command line end to end.

## License

MIT. Copyright (c) Aryanmouli Cherupalli.
