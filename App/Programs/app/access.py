"""Who may see what. It goes by a person's job, so a change of job counts at once.

A  client, linked people, contact details      D  withdrawals, transfers, charges, amount
B  contacts and tasks                          E  ID, address, company and trust papers
C  support notes, who may speak for a client   F  source of wealth, and the papers that prove it
Groups G (AML information), H (complaints) and J (connections) are not in the CRM. others.py reads them in the other tools.
"""
from dataclasses import dataclass

from app.rules import value


@dataclass(frozen=True)
class Access:
    groups: frozenset = frozenset()
    one_at_a_time: bool = False  # the Data Protection Officer looks at one person, and never at a list
    adds_papers: bool = False  # Customer Services, Client Care and New Business
    aml: bool = False  # may ask about group G, which stays in the AML agent
    complaints: str = ""  # what this person sees of group H, which stays in the complaints agent
    leads: bool = False  # the team leader, who reads the words of a possible client when somebody may be in danger
    name: str = ""  # the sign-in name, because a handler sees only their own complaints


    @property
    def possible(self):
        """How much of a possible client this person sees (section 5, rule 9): "all" for the teams that work on an application, "little", or "nothing"."""
        return "all" if "F" in self.groups else "little" if "B" in self.groups else "nothing"


ADDS_PAPERS = {"New joiner in Customer Services", "Customer Services adviser", "Customer Services team leader", "Client Care desk lead", "New Business adviser", "Head of New Business"}
TEAM_LEADER = "Customer Services team leader"
ONE_AT_A_TIME = {"Data Protection Officer"}


def of(account):
    """The groups of a job are in rules.json. A job that is not in the list sees nothing."""
    job = account["job"]
    return Access(frozenset(value("who_sees_what").get(job, "")), one_at_a_time=job in ONE_AT_A_TIME, adds_papers=job in ADDS_PAPERS, aml=job in value("who_sees_aml"),
                  complaints=value("who_sees_complaints").get(job, ""), leads=job == TEAM_LEADER, name=account.get("name", ""))
