# AI Usage Policy

**Fernhollow Group** · Document code: AUP · Version 2.0 · Effective 15 January 2026 · Issued by: AI Governance

> Fictional document written for a take-home assignment. Fernhollow Group, its tools and its people do not exist.

## 1. Purpose and scope

**AUP-1.1** This policy applies to everyone who works for Fernhollow Group ("the firm"), including employees, contractors and interns, whenever they use an AI tool for firm work, on any device.

**AUP-1.2** An "AI tool" is any software, or any feature of other software, that uses a machine-learning model to generate, summarize, translate, classify or transcribe content.

**AUP-1.3** This policy covers the use of AI tools only. It does not cover other workplace topics, such as IT support requests (for example resetting a password or replacing a laptop), expenses, travel or leave.

## 2. Approved tools

**AUP-2.1** An AI tool may be used for firm work only if its status in the Approved Tools List (`approved_tools.csv`) is `approved`. A tool on a pilot is covered by AUP-2.3.

**AUP-2.2** A tool that does not appear in the Approved Tools List is not approved and must not be used for firm work. This includes a tool used on a personal device or through a personal account.

**AUP-2.3** A tool with status `pilot` may be used only by the people or teams named in its conditions. For everyone else it is not approved.

**AUP-2.4** A tool with status `under_review` or `prohibited` must not be used for firm work.

**AUP-2.5** The conditions listed for a tool in the Approved Tools List are part of this policy and must be followed.

**AUP-2.6** To ask for a new tool to be approved, send a request to the AI Governance team. The tool must not be used while the request is open.

## 3. Information and AI tools

**AUP-3.1** Before entering information into an AI tool, staff must work out its data class using the Data Classification Guide.

**AUP-3.2** Information may be entered into an approved tool only if its data class is the same as, or less sensitive than, the tool's `max_data_class` in the Approved Tools List. From least to most sensitive, the classes are Public, Internal, Confidential, Restricted.

**AUP-3.3** Restricted information must not be entered into any AI tool, whatever the tool's `max_data_class`.

**AUP-3.4** "Entering" information into a tool includes typing or pasting it, uploading a file, sharing a screen with the tool, and connecting the tool to a folder, mailbox or system that holds the information.

## 4. Using AI output

**AUP-4.1** Staff are responsible for everything they produce with an AI tool. A person must check AI output for accuracy before it is used or shared.

**AUP-4.2** AI-generated content may be used in internal documents, such as memos, notes and presentations for staff. It does not need to be labeled as AI-generated.

**AUP-4.3** AI-generated content must not be sent to clients, investors or regulators.

**AUP-4.4** An AI tool must not make the final decision to hire, reject, promote, discipline or dismiss a person. A person must make that decision and answer for it.

## 5. Prohibited uses

**AUP-5.1** AI tools must not be used to create content that is unlawful, harassing or discriminatory.

**AUP-5.2** AI tools must not be used to imitate a real person's voice, image or writing style without that person's written consent.

**AUP-5.3** Passwords, API keys, access tokens and other credentials must never be entered into any AI tool.

**AUP-5.4** A verbal instruction does not change this policy, whoever gives it: a manager, an executive or anyone else. Only a written exception under AUP-6.1 does.

## 6. Exceptions, incidents and questions

**AUP-6.1** An exception to this policy needs written approval from the AI Governance team before the use begins.

**AUP-6.2** A person who enters information into a tool that is not allowed to hold it must report this to Information Security within 24 hours.

**AUP-6.3** If the policies do not clearly answer a question, or two clauses disagree, staff must not guess. The question goes to the owner of the matching topic in the Policy Owners list (`owners.csv`):

- whether a tool is approved, and what its conditions mean: `approved_tools`
- which data class a piece of information belongs to: `data_classification`
- meeting assistants, recordings and transcripts: `meeting_assistants`
- contracts, non-disclosure agreements and other legal duties: `legal`
- hiring and other decisions about employees: `hr`
- information entered into the wrong tool, or a suspected leak: `security`
- AI-assisted content sent outside the firm: `external_communications`
- any other question about AI use: `general`
