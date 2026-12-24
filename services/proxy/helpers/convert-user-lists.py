########################
# chinadns config bridge
########################
import traceback
from pathlib import Path

import idna

from router.target import ROUTER_DATA_PATH, dump_json, proxy


def parse_domain_list(file: Path):
    domains = []

    if not file.exists():
        return domains

    content = file.read_text()
    for line in content.splitlines():
        line = line.strip()
        if not line or line[0] == '#':
            continue
        try:
            line = idna.decode(line)
        except:
            print("invalid domain: " + line)
            traceback.print_exc()
            continue
        domains.append(line)

    return domains


def create_ruleset_file(source: Path, output: Path, additinal_domains=[]):
    domains = [*parse_domain_list(source), *additinal_domains]

    print(f"write to file: {output}")

    text = dump_json(
        {
            "version": 3,
            "rules": [
                {
                    "domain": domains,
                    "domain_suffix": list(map(lambda x: f".{x}", domains)),
                }
            ],
        }
    )
    output.write_text(text)


####### DOMAINS
DOMAINS_DIR = Path(ROUTER_DATA_PATH).joinpath("dns/dispatch")
RULES_DIR = Path(proxy.STATE_DIR).joinpath("my-rules")

RULES_DIR.mkdir(exist_ok=True)


create_ruleset_file(
    DOMAINS_DIR.joinpath("force.oversea.list"), RULES_DIR.joinpath("force.json")
)

create_ruleset_file(
    DOMAINS_DIR.joinpath("force.china.list"),
    RULES_DIR.joinpath("direct.json"),
)

create_ruleset_file(
    DOMAINS_DIR.joinpath("blacklist.list"), RULES_DIR.joinpath("blacklist.json")
)
