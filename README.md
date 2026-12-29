# AI CRM

**A CRM for a pensions and investments company. An AI model reads papers, prepares notes and answers questions about clients, and a person confirms what isn't certain.**

Part of [my portfolio](https://jenozblesson-dev.github.io/#crm) of AML and AI projects.

![The home page, with the most urgent client first](screenshots/home-page.png)

> This is a personal project. The company, Fernhaven Wealth, and its staff, clients and papers are made up. The AI makes mistakes, so check what it prepares. It is not financial or legal advice.

## The problem

Client facts arrive in application forms, letters, emails and phone calls. Staff type them in by hand, and each team keeps its own list. Then nobody knows which address is right, which paper is missing, or who promised to call back.

This CRM keeps one record for each client. The AI does the reading and typing, and staff check it.

## What it does

- **Keeps one record for each client,** whether a person, a joint account, a company or a trust.
- **Reads papers.** It finds the client, the type of paper and the details, and shows where each detail stands.
- **Answers typed questions,** such as "Who is still waiting for a call back?". The AI plans the search, and the program finds the records and counts them.
- **Shows who needs attention today,** such as a promised call that nobody made or a late payment.
- **Takes on new clients.** It reads the application form, lists the missing papers, asks for them and sends reminders.

<img src="how-it-works.png" width="760" alt="Flow chart: a file or note arrives, the AI model reads it, the program checks the reading, clear details are saved, a person confirms the rest, and everything goes into one client record">

**What a person decides:** every scan, photo, note and email, every doubt, and whether a new client can be accepted. The AI model never deletes a record and never makes a payment.

## See it work

**One client on one page**

![A client's page, with the key facts, the latest calls and the papers](screenshots/client-page.png)

**A new client, from the form to the open account**

![A new client's application, with the papers and the steps that are done](screenshots/new-client.png)

## Results

These are practice runs with made-up data. The AI answered 28 of 30 questions correctly, and 11 of 12 questions that it had not seen before. It read all 10 PDFs with real text correctly, and 15 of 20 scans and photos. All 26 practice application forms were read correctly on the second try, after corrections. Notes were less reliable, so a person confirms every one.

## Limitations

- **It can misread a scan or handwriting.** A person must check it.
- **It can misunderstand a question.** It shows how it understood the question, so you can see that.
- **It uses a small AI model,** so that it fits on a laptop. Reading one paper can take over a minute.
- **The money laundering checks and the account opening are stand-ins in this copy.** They belong to other apps. Here the checks approve every new client, and check nothing.
- **It is a demo on one computer.** No real email is sent, and "today" is always 4 January 2027.

## At a glance

| | |
| --- | --- |
| **Type** | CRM with an AI model for reading, preparing and searching, and new client onboarding |
| **AI model** | Google's Gemma 4 (`gemma4:e4b`), an open model |
| **Second reader for scans** | RapidOCR |
| **Built with** | Python, FastAPI, SQLite and plain web pages |
| **Runs on** | A Windows laptop, with Ollama. No paid service, and no internet after the first download |

## Part of one company

This app is one of six for the same made-up company, Fernhaven Wealth. Five of them pass news to each other, with the CRM in the middle.

![The apps in order: a new client applies in the CRM, Policy admin opens the account, Payments matches the money, the client signs in to the Client portal, the Complaints agent handles a complaint, and the CRM shows the news from all of them](screenshots/apps-together.png)

When a client asks to take money out in the portal, Policy admin handles the request and Payments sends the money.

All five run together on my laptop. This download runs on its own, and practice data takes the place of the other apps.

## My other projects

| Project | What it does |
| --- | --- |
| [Company assistant](https://github.com/jenozblesson-dev/AI-RAG-Assistant) | Answers staff questions from the company's documents, and shows the source |
| [Policy admin](https://github.com/jenozblesson-dev/AI-Policy-Admin) | Keeps the accounts, withdrawals and charges, and the money laundering reviews |
| [Payments](https://github.com/jenozblesson-dev/AI-Payments) | Matches money that arrives, and sends money out |
| [Client portal](https://github.com/jenozblesson-dev/AI-Client-Portal) | Clients see their account and send requests |
| [Complaints agent](https://github.com/jenozblesson-dev/AI-Complaints-Agent) | Logs complaints, tracks deadlines and prepares the reply |
| [UK AML language model](https://github.com/jenozblesson-dev/AI-UK-AML) | A small language model about UK money laundering rules, trained from scratch. A separate project |

## Run it on your own computer

You need Windows, Python 3.13 and [Ollama](https://ollama.com/).

1. Download this repository.
2. Get the AI model: `ollama pull gemma4:e4b`. This is a download of several gigabytes.
3. In the folder `App/Programs`, run `python -m venv .venv` and then `.venv\Scripts\pip install -r requirements.txt`.
4. Double-click `Start CRM.bat`. On the first start, one button creates the made-up accounts and shows their passwords once.
5. Sign in as `service`, and ask in the box at the top: Who is still waiting for a call back? The app shows how it understood the question. Press "Search" to get the answer.

**To add a paper,** press "Add" and choose a file from `App/Programs/tests/papers`.

**To take on a new client,** sign in as `newbusiness`. Press "Add" and choose the files of one folder in `App/New clients/tests/applications`, starting with the application form. The app asks if the original paper came by post. Then open "New clients" to follow the application. It appears there after a minute or two, so reload the page.

## Sources and licence

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The full list of sources is in `App/Shared/CREDITS.md`. Gemma 4 is used under the Apache 2.0 licence, and is not part of this repository.
