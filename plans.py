"""Read specific tariffs only. The caller checks robots.txt for all downloads."""

import re
from decimal import Decimal
from html import unescape

ALIBABA_SPECS = "https://www.alibabacloud.com/help/en/simple-application-server/product-overview/instance-families/"
FX = "https://api.frankfurter.dev/v1/latest?base=EUR&symbols=USD"


def plain_text(markup):
    markup = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", markup, flags=re.S | re.I)
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def require(text, *fragments):
    for fragment in fragments:
        if fragment not in text:
            raise ValueError(f"Expected pricing evidence missing: {fragment}")


def match(text, pattern):
    result = re.search(pattern, text)
    if not result:
        raise ValueError(f"Plan layout changed near {pattern[:38]}")
    return result.groups()


def cents(price):
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", price):
        raise ValueError(f"Invalid monetary amount: {price}")
    return int(Decimal(price) * 100)


def plan(slug, identifier, label, price, cpu, ram, disk, transfer, *, ipv4="Included",
         kind="Monthly", currency="USD", term=1, **extra):
    return dict(slug=slug, id=identifier, plan=label, kind=kind,
                currency=currency, monthly_cents=cents(price), term_months=term,
                vcpu=int(cpu), memory=ram, disk=disk, transfer=transfer,
                ipv4=ipv4, **extra)


def lightsail(html):
    v4, v6 = html.split('id="Bundles_with_IPv6_address_only"', 1)
    v4 = v4.split('id="Bundles_with_public_IPv4_address"', 1)[1]
    for section, memory, identifier, label, ipv4 in [
        (v6, "512 MB", "lightsail-v6", "Linux · IPv6", "IPv6 only"),
        (v4, "0.5 GB", "lightsail-512", "Linux · 512 MB", "Included"),
        (v4, "1 GB", "lightsail-1gb", "Linux · 1 GB", "Included"),
    ]:
        linux = plain_text(section).split("Linux/Unix General Purpose ", 1)[1].split("Memory optimized")[0]
        price, cpu, disk, transfer = match(
            linux, rf"\$([\d.]+) USD/mo {re.escape(memory)} Memory (\d+) vCPUs?\** "
                   r"([\d.]+ GB) SSD Disk ([\d.]+ TB) Transfer")
        yield plan("aws-lightsail", identifier, label, price, cpu, memory, disk, transfer, ipv4=ipv4)


def droplets(html):
    require(plain_text(html), "For Bundled Plans, a public IPv4 is included at no extra cost")
    table = html.split(">Basic Droplets<", 1)[1].split("</table>", 1)[0]
    for memory, identifier in [("512 MiB", "droplet-512"), ("1 GiB", "droplet-1gb")]:
        cpu, transfer, disk, price = match(
            plain_text(table), rf"\b{memory} (\d+) vCPUs? ([\d,]+ GiB) (\d+ GiB) \$[\d.]+ \$\s*([\d.]+)\b")
        yield plan("digitalocean", identifier, "Basic Regular", price, cpu, memory, disk, transfer)


def alibaba(html, download):
    # The ECS landing page advertises a separate, one-time annual SAS offer.
    sku = "swas.s.c2m05s20b1.linux"
    card = next(c for c in unescape(html).split('"buyCard":') if sku in c)
    require(card, "1:Month", "regionId=cn-hongkong", "Alibaba Cloud Linux",
            "SAS 2vCPU 0.5GiB", "20 GiB", "200 Mbit/s")
    price, = match(card, r'"price":"<span>\$<b>([\d.]+)</b>/month</span>"')
    specs = plain_text(download(ALIBABA_SPECS))
    require(specs, sku + " 2 0.5 20 No fixed data transfer plan (no charge for traffic) Up to 200 BGP 1 IPv4")
    yield plan("alibaba-cloud", sku, "SAS · Hong Kong", price, 2, "0.5 GiB", "20 GiB",
               "Up to 200 Mbps", spec_source=ALIBABA_SPECS)


def atlantic(html):
    text = plain_text(html)
    require(text, "On-Demand 1-Year 3-Year", "SSD Transfer Linux Windows", "All Servers include one IPv4")
    ram, cpu, disk, transfer, price = match(
        text, r"General Purpose G3\.2GB (\d+GB) (\d+) (\d+GB) (\d+ TB) \$([\d.]+)/mo \$[\d.]+/hr")
    yield plan("atlantic-net", "g3-2gb", "G3.2GB · Linux", price, cpu, ram, disk + " SSD",
               transfer, kind="On demand")


def hetzner(html):
    require(unescape(html), "type=cpx02&useIPv4=true&useIPv6=false&usePrivateNet=false&location=hel1")
    text = plain_text(html)
    require(text, "Price incl. IPv4")
    row = text.split("CPX02 ", 1)[1].split("CPX12 ", 1)[0]
    cpu, ram, disk = match(row, r"^(?:New )?(\d+) AMD (\d+ GB) (\d+ GB NVMe)")
    traffic, price = match(row, r"eu-central HEL1 Traffic inclusive (\d+ TB) [^/]+/month € ([\d.]+) per month, excl\. VAT")
    yield plan("hetzner", "cpx02-hel1", "CPX02 · Helsinki", price, cpu, ram, disk, traffic,
               currency="EUR", kind="Excl. VAT")


def ionos(html):
    text = plain_text(html)
    require(text, "1x IPv4 address per server included", "Unlimited traffic", "up to 1 Gbps")
    price, cpu, ram, disk = match(
        text, r"VPS S\+ Only \$\s*([\d.]+) /month Cancel anytime (\d+) vCore CPU (\d+ GB) RAM (\d+ GB NVMe)")
    yield plan("ionos", "vps-s-plus", "VPS S+", price, cpu, ram, disk, "Unlimited · 1 Gbps")


def ovh(html):
    text = plain_text(html)
    require(text, "Included Dedicated IPv4")
    price, cpu, ram, disk, speed = match(
        text, r"VPS-1 Starting at \$([\d.]+) /month Configure (\d+) vCores (\d+ GB) RAM "
              r"(\d+ GB SSD NVMe) Weekly backup included Unlimited traffic (\d+ Mbps) public bandwidth")
    yield plan("ovhcloud", "vps-1", "VPS-1 · US", price, cpu, ram, disk, "Unlimited · " + speed, kind="From")


def scala(html):
    intro, renewal, monthly = match(
        html, r'"planIndex":0,"triennially":\{[^}]+\},"annually":\{"baseprice":"([\d.]+)",'
              r'"renewalprice":"([\d.]+)"\},"monthly":\{"baseprice":"([\d.]+)"')
    row = plain_text(html).split("Build #1 Turbo-fast", 1)[1].split("Advanced Features", 1)[0]
    require(row, f"$ {intro} /mo Get Started $ {renewal} /mo when you renew", "Dedicated IP Address")
    cpu, ram, disk = match(row, r"(\d+) CPU Cores (\d+ GB) RAM (\d+ GB NVMe SSD) Unmetered Bandwidth")
    # The offer promises a dedicated IP without naming the protocol.
    discount = re.search(r"(\d{1,2}) % OFF Build #1 Turbo-fast", plain_text(html))
    for price, term in [(intro, 12), (monthly, 1)]:
        billing = dict(kind="First year", renewal_cents=cents(renewal)) if term == 12 else {}
        if term == 12 and discount:
            billing["discount_percent"] = discount[1]
        yield plan("scalahosting", f"build-1-{term}", "Managed Build #1", price, cpu, ram, disk,
                   "Unmetered", term=term, ipv4="Unconfirmed", **billing)


PARSERS = {"aws-lightsail": lightsail, "alibaba-cloud": alibaba, "atlantic-net": atlantic,
           "hetzner": hetzner, "ionos": ionos, "ovhcloud": ovh, "scalahosting": scala,
           "digitalocean": droplets}
