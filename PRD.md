Writing
PRODUCT REQUIREMENTS DOCUMENT (PRD)

Meow Meow

AI-Assisted Investigative Intelligence Platform

Document Version: 1.0
Product Name: Meow Meow
Product Category: Data Intelligence, Investigation and AI-Assisted Analytics
Document Status: Development Specification
Target Platform: Web Application
Primary Technology: Python, Streamlit, SQLite, NetworkX, Plotly and AI APIs

---

1. Executive Summary

Meow Meow is an AI-assisted investigative intelligence platform designed to integrate structured datasets, identify entities, discover relationships, detect unusual patterns and support investigations through interactive visualisations and AI-powered analysis.

The platform allows analysts to import data from multiple sources, organise it into projects and investigations, explore relationships between entities, identify potential connections across investigations and generate evidence-referenced reports.

Unlike a conventional data visualisation application, Meow Meow combines data integration, entity resolution, graph analytics, anomaly detection, evidence provenance and agentic AI into a unified investigative workflow.

The platform is inspired by the broader capabilities of modern intelligence and data integration platforms, while focusing on a manageable, lightweight implementation suitable for individual analysts, research environments and small-scale investigative datasets.

1.1 Product Vision

To provide an accessible investigative intelligence environment where analysts can transform disconnected datasets into connected, explorable and evidence-supported intelligence.

1.2 Core Workflow

Data → Entities → Relationships → Analysis → AI Investigation → Evidence-backed Reports

---

2. Problem Statement

Organisations and investigators frequently work with information distributed across multiple files, databases and data sources.

This information may contain valuable connections, but discovering them manually can be difficult and time-consuming.

Common problems include:

- Information scattered across different datasets.
- Inconsistent entity names and identifiers.
- Difficulty identifying relationships between records.
- Limited visibility into indirect connections.
- Difficulty discovering entities shared across multiple investigations.
- Manual identification of unusual activity.
- Lack of traceability between analytical findings and original records.
- Time-consuming preparation of investigative reports.

Traditional spreadsheet-based workflows make it difficult to understand complex relationships between large numbers of entities.

Meow Meow aims to address these problems through unified data ingestion, entity modelling, graph exploration, analytical tools and AI-assisted investigations.

---

3. Product Objectives

The primary objectives are:

1. Provide a unified environment for importing and organising structured data.
2. Convert imported records into identifiable entities and relationships.
3. Support entity resolution and investigation-specific entity merging.
4. Allow analysts to explore relationships through interactive graph visualisations.
5. Discover connections across multiple investigations within a project.
6. Identify unusual entities, transactions and behavioural patterns.
7. Provide an AI investigator capable of conducting multi-step analytical workflows.
8. Maintain traceability between findings and original source records.
9. Generate structured reports containing supporting evidence and analytical observations.
10. Provide a professional, lightweight interface that can operate on a standard personal computer.

3.1 Success Criteria

The product should demonstrate that it can:

- Successfully import CSV and JSON datasets.
- Identify and represent entities from imported information.
- Construct meaningful relationships between entities.
- Identify potential duplicate records.
- Maintain separate merge decisions across investigations.
- Discover shared entities across investigations.
- Perform graph exploration and analytical operations.
- Identify configured anomalies and explain why they were flagged.
- Execute multi-step AI investigations using application tools.
- Reference original source records in generated findings.
- Export structured investigative reports.

---

4. Target Users

4.1 Primary User: Investigator / Analyst

An individual who imports datasets, examines entities, investigates relationships and prepares analytical reports.

Requirements:

- Create and manage projects.
- Create multiple investigations.
- Import datasets.
- Explore entities and relationships.
- Review duplicate suggestions.
- Add investigation notes.
- Run analytical operations.
- Use the AI investigator.
- Generate reports.

4.2 Secondary User: Data Analyst / Researcher

A user interested in identifying patterns and relationships across structured datasets.

Requirements:

- Explore connected data.
- Apply graph analytics.
- Identify unusual patterns.
- Compare entities and records.
- Export analytical results.

4.3 Product Administration

The application should provide administrative and audit functionality without requiring a user authentication or role-management system in the initial version.

---

5. Product Architecture and Organisation

5.1 Hierarchical Structure

The application follows this hierarchy:

Projects → Investigations → Analytical Context

A project is the primary container for related datasets and investigations.

An investigation is an individual analytical workspace within a project.

Projects

Each project should contain:

- Project name.
- Creation timestamp.
- Project-wide datasets.
- Original imported records.
- Shared entities and relationships.
- Multiple investigations.
- Project-wide audit history.
- Project-wide AI conversation access.

Investigations

Each investigation should contain:

- Investigation name.
- Creation timestamp.
- Investigation-specific entity merge decisions.
- Analyst notes.
- Analytical findings.
- AI conversation history.
- Saved analysis.
- Investigation-specific audit information.
- Reports.

5.2 Data Separation

The application must distinguish between project-level data and investigation-specific decisions.

Project-level information includes original records, imported datasets and source entities.

Investigation-level information includes analytical decisions, notes, entity merges and findings.

This separation is essential because two investigations may interpret the same underlying information differently.

For example:

- Investigation 1 treats R. Sharma and Rahul Sharma as separate entities.
- Investigation 2 merges them into a single entity named Rahul Sharma (merged).

The decision in Investigation 2 must not modify Investigation 1.

---

6. Functional Requirements

6.1 Projects Management

Priority: Critical

The Projects page must be the application's landing page.

Requirements:

- Display existing projects as rectangular cards.
- Display a plus icon inside a light-grey square when no projects exist.
- Label the creation option "Create new project".
- Create a project card when the user selects the creation option.
- Assign a default project name.
- Record the creation date and time.
- Allow project renaming.
- Preserve the original creation timestamp after renaming.
- Allow users to open a project.
- Persist project information between application sessions.

Acceptance Criteria

- A new project can be created.
- The project appears on the Projects page.
- Renaming does not change its creation timestamp.
- Opening the project displays its investigations and shared data.

6.2 Investigation Management

Priority: Critical

Each project must support multiple investigations.

Requirements:

- Create investigations within a project.
- Assign a default investigation name.
- Record creation timestamps.
- Allow investigation renaming.
- Preserve original timestamps.
- Display investigations as cards.
- Open an investigation.
- Maintain investigation-specific analytical context.

Acceptance Criteria

- Multiple investigations can exist inside one project.
- Investigations share project-level data.
- Investigation-specific notes, merges and findings remain separate.

6.3 Data Ingestion

Priority: Critical

The platform must support structured data ingestion.

Initial Supported Formats

- CSV
- JSON

Potential Data Categories

- People.
- Organisations.
- Accounts.
- Transactions.
- Devices.
- Phone numbers.
- Email addresses.
- IP addresses.
- Domains and URLs.
- Complaints.
- Cases.
- Locations.
- Evidence records.

Requirements

- Upload files manually.
- Inspect imported columns and fields.
- Map imported fields to application entities and relationships.
- Validate records.
- Identify missing or invalid values.
- Preserve original uploaded files.
- Associate records with their source files.
- Record import timestamps.
- Store source-record identifiers.
- Prevent accidental duplicate imports where possible.
- Maintain import history.

Data Mapping

The application should allow users to map source fields to standard entity attributes.

For example:

Imported Field| Application Attribute
customer_name| Person name
account_no| Account identifier
transaction_value| Transaction amount
mobile| Phone number

The mapping process should not silently discard original fields.

Acceptance Criteria

- CSV and JSON files can be imported.
- Invalid files produce understandable errors.
- Original records remain traceable.
- Imported records can be used by investigations within the project.

6.4 Entity Management and Resolution

Priority: Critical

The platform must identify entities represented in imported records.

Requirements:

- Identify entities using configured attributes.
- Generate unique entity identifiers.
- Identify potential duplicate entities.
- Display duplicate suggestions.
- Show matching attributes.
- Provide a matching rationale or confidence score.
- Allow analysts to accept or reject suggestions.
- Support investigation-specific merges.
- Support unmerging.
- Preserve original entities and records.

Merged Entity Behaviour

A merged entity must:

- Have its own identifier.
- Have a display name.
- Reference its original member entities.
- Preserve source-record provenance.
- Be visible in the investigation graph.
- Be reversible through an unmerge operation.

Merging must not globally modify the original project entities.

Acceptance Criteria

A merge performed in one investigation must not affect the entity representation in another investigation.

Unmerging must restore the original entity representation without deleting original records.

6.5 Relationship Management

Priority: Critical

The application must represent relationships between entities.

Examples:

- Person owns Account.
- Account transferred money to Account.
- Person uses Device.
- Person associated with Phone Number.
- Account associated with Complaint.
- Device connected to IP Address.
- Organisation owns Account.

Each relationship should support:

- Unique relationship identifier.
- Source entity.
- Target entity.
- Relationship type.
- Direction.
- Supporting source records.
- Relevant timestamps.
- Provenance information.

Relationships must be distinguishable from assumptions or inferred connections.

6.6 Graph Explorer

Priority: Critical

The Graph Explorer provides an interactive representation of entities and relationships.

Requirements:

- Display entities as nodes.
- Display relationships as edges.
- Support node selection.
- Display entity details.
- Display relationship details.
- Expand connected entities.
- Search for entities.
- Filter by entity type.
- Filter by relationship type.
- Filter by direction: incoming, outgoing or both.
- Find paths between entities.
- Display connected entities.
- Support configurable relationship depth.
- Support investigation-specific merged entities.
- Support cross-investigation exploration.

Graph Analytics

The application should support:

1. Community detection.
2. Degree centrality.
3. Betweenness centrality.
4. Closeness centrality.
5. Shared-entity discovery.
6. Shortest-path analysis.
7. Connected-component analysis.

Performance Requirements

The graph explorer must support configurable node and edge limits.

It should use progressive exploration where practical.

Large graph requests should produce performance warnings and allow the analyst to narrow the exploration.

There should be no arbitrary fixed relationship-depth limit of four.

Acceptance Criteria

- Analysts can explore entities and relationships interactively.
- Relationship filters work correctly.
- Paths between connected entities can be retrieved.
- Graph expansion does not repeatedly process the same nodes.
- Large graph operations have configurable safeguards.

6.7 Anomaly Detection

Priority: High

The application must identify unusual patterns in available data.

Planned Detection Categories

Transaction anomalies

- Unusually large transactions.
- Unusual transaction frequencies.
- Repeated transfers.
- Unusual transaction chains.

Temporal anomalies

- Unusual activity periods.
- Sudden increases in transaction frequency.
- Unusual sequences of activity.

Behavioural anomalies

- Deviations from historical patterns.
- Unusual changes in entity activity.

Network anomalies

- Unusual connectivity.
- Unusual numbers of connected entities.
- Entities connected to multiple investigations.

Output Requirements

Every anomaly should include:

- Entity or transaction identifier.
- Anomaly category.
- Detection reason.
- Relevant measurements.
- Supporting records.
- Severity or ranking, where appropriate.

An anomaly is an analytical indicator, not proof of fraud or criminal activity.

Acceptance Criteria

- The application identifies configured unusual patterns.
- Results include explanations.
- Supporting records can be retrieved.
- Analysts can distinguish anomalies from verified findings.

6.8 Investigation Notes and Annotations

Priority: High

Analysts must be able to attach notes to entities and relationships.

Each note should contain:

- Note identifier.
- Associated entity or relationship.
- Investigation identifier.
- Analyst label.
- Note content.
- Creation timestamp.

Notes must be accessible to the AI investigator.

Information Classification

The platform must distinguish:

1. Source Evidence — Information originating from imported records.
2. Analyst Note — Information entered by an analyst.
3. AI Hypothesis — A possible interpretation generated by AI.
4. Verified Finding — An analytical conclusion supported by sufficient evidence.

An analyst note must not automatically become verified evidence.

The AI must identify unverified assumptions when using notes in its analysis.

6.9 Evidence Provenance

Priority: High

The platform must preserve the origin and traceability of analytical information.

Requirements

For imported data:

- Original filename.
- Source system, where known.
- Original record identifier.
- Source row or record reference.
- Import timestamp.
- Analyst label.
- SHA-256 hash of the original file.
- Original file preservation.

For relationships:

- Relationship identifier.
- Supporting source records.
- Relationship creation method.
- Relevant transformation history.

For findings:

- Finding identifier.
- Supporting entity identifiers.
- Supporting relationship identifiers.
- Source-record references.
- AI-generated explanation.
- Relevant uncertainty or limitations.

Evidence Viewer

Users should be able to open an evidence reference and inspect the corresponding original record.

The system should preserve a history of relevant modifications and transformations.

Scope limitation: This is a focused provenance implementation for an analytical application. It must not be represented as a legally certified chain-of-custody system.

6.10 AI Investigator

Priority: Critical

The AI Investigator is a central component of Meow Meow.

It must function as a tool-using investigative agent rather than a simple conversational chatbot.

Core Capabilities

- Search entities.
- Retrieve entity details.
- Retrieve connected entities.
- Explore relationships.
- Find paths.
- Retrieve relationship history.
- Run anomaly detection.
- Retrieve source evidence.
- Read analyst notes.
- Discover cross-investigation connections.
- Perform multi-step analysis.
- Generate structured reports.

Agentic Workflow

The agent should:

1. Receive an investigative question.
2. Determine what information is required.
3. Select relevant application tools.
4. Execute searches and analytical operations.
5. Inspect returned results.
6. Decide which additional tools are needed.
7. Follow relevant connections.
8. Retrieve supporting evidence.
9. Form an evidence-supported interpretation.
10. Generate a structured response or report.

The agent should be able to adapt its next action based on the results of earlier tool calls.

Project-Wide Investigation

The AI must be able to explore the entire project's data.

It must not be restricted to the currently selected investigation.

When identifying a connection from another investigation, it must:

- Identify the relevant investigation.
- Identify the associated records.
- Distinguish selected-investigation information from cross-investigation information.
- Explain why the connection is relevant.

AI Reliability Requirements

The agent must:

- Never invent source records.
- Never fabricate relationships.
- Distinguish evidence from hypotheses.
- Identify missing information.
- Explain uncertainty.
- Avoid treating anomalies as proof.
- Reference source-record and relationship identifiers.
- Require human approval before destructive operations.

The AI should not independently execute entity merges or unmerges.

6.11 AI Conversation Management

Priority: High

AI conversations must be organised by investigation.

Requirements:

- Create conversations.
- Store conversation history.
- Associate conversations with investigations.
- Preserve timestamps.
- Filter conversations by investigation.
- Provide an all-project conversations view.
- Maintain relevant conversation context.
- Allow analysts to reopen previous conversations.

Project-wide AI searches must still retain the identity of the investigation or investigations associated with discovered records.

6.12 AI Provider Configuration

Priority: High

The platform should support multiple AI providers.

Initial intended providers:

- Groq.
- Google Gemini.
- OpenRouter.

Requirements

- Configure API keys separately for each provider.
- Select available models.
- Test provider connectivity.
- Test model responses.
- Test function/tool calling.
- Test multi-step tool execution.
- Track usage and provider errors.
- Allow manual provider switching.
- Support fallback to another configured provider where appropriate.

A model must not be considered agent-compatible merely because it can generate normal text.

It must pass the application's tool-calling compatibility tests.

API keys must be stored securely and must not be committed to source control.

Provider availability, pricing and free-tier restrictions must be checked during implementation.

6.13 Report Generation

Priority: High

The application must generate structured investigative reports.

Report Structure

1. Report title.
2. Project and investigation details.
3. Investigative question.
4. Executive summary.
5. Entities examined.
6. Relationships discovered.
7. Analytical findings.
8. Anomalies identified.
9. Cross-investigation connections.
10. Supporting source records.
11. Relevant graph paths.
12. Analyst notes.
13. AI hypotheses.
14. Limitations and uncertainty.
15. Conclusion.

Requirements

- Generate reports from AI investigations.
- Include source references.
- Include entity and relationship identifiers.
- Distinguish verified findings from hypotheses.
- Allow report export.

The report must not present unsupported AI-generated conclusions as established facts.

6.14 Administration and Audit Logs

Priority: High

The application must maintain project-wide audit information.

Logged Activities

- Project creation.
- Project renaming.
- Investigation creation.
- Investigation renaming.
- Data imports.
- Entity creation.
- Entity merges.
- Entity unmerges.
- Analyst notes.
- AI conversations.
- Analytical operations.
- Report generation.

Audit Filters

- Investigation.
- Activity type.
- Entity.
- Analyst label.
- Date range.

The user must be able to view all project activities or filter activities by investigation.

The initial application does not require user accounts, authentication or role-based access control.

---

7. User Interface Requirements

7.1 Application Identity

The displayed application name must always be:

Meow Meow

7.2 Landing Page

The application opens on the Projects page.

Projects are displayed as rectangular cards.

The creation option must use a plus sign inside a light-grey square on a white background.

7.3 Navigation

The application should use a horizontal top navigation ribbon.

The ribbon background colour is:

Nightfall — #2C3E50

The working area should use a white background.

Navigation should include:

- Projects.
- Overview.
- Data Ingestion.
- Entity Resolution.
- Graph Explorer.
- Intelligence.
- AI Investigator.
- Administration.

Project and investigation selection should provide the appropriate navigation context.

7.4 Visual Design

Design requirements:

- Professional appearance.
- White working area.
- Dark blue-grey navigation ribbon.
- Square or sharp-cornered controls.
- Minimal visual clutter.
- Clearly differentiated data cards.
- Light-grey backgrounds for entity-resolution suggestions.
- Consistent spacing and typography.

Avoid unnecessary promotional text and decorative explanations.

The interface should prioritise analytical work over marketing-style presentation.

---

8. Non-Functional Requirements

8.1 Performance

The application should operate comfortably on a standard laptop with approximately 8 GB RAM.

Requirements:

- Avoid unnecessary background processing.
- Use SQLite for lightweight persistence.
- Apply configurable graph limits.
- Avoid loading unnecessarily large datasets into memory.
- Use efficient graph traversal.
- Provide understandable warnings for expensive operations.

8.2 Reliability

- Database changes must persist.
- Project and investigation timestamps must remain stable.
- Original records must not be accidentally overwritten by analytical operations.
- Investigation-specific decisions must remain isolated.
- Failed imports must not corrupt existing data.

8.3 Maintainability

The codebase should use modular components.

Suggested modules:

- Application interface.
- Project management.
- Investigation management.
- Database layer.
- Data ingestion.
- Entity management.
- Entity resolution.
- Relationship management.
- Graph analytics.
- Anomaly detection.
- Evidence and provenance.
- AI provider integration.
- AI agent and tools.
- Report generation.
- Audit logging.

8.4 Portability

The application should support local Windows execution.

Cloud deployment may be considered after local functionality has been validated.

8.5 Security

Although the initial version does not require authentication, it must:

- Protect API keys.
- Avoid exposing secrets in logs.
- Avoid committing credentials.
- Validate uploaded files.
- Handle malformed input safely.
- Clearly distinguish analyst-entered information from imported evidence.

The absence of authentication makes the initial version unsuitable for sensitive real-world investigative records in shared or publicly accessible deployments.

---

9. Technical Architecture

9.1 Proposed Technology Stack

Component| Technology
Frontend and application interface| Streamlit
Backend logic| Python
Database| SQLite
Graph processing| NetworkX
Graph visualisation| Plotly
Entity matching| RapidFuzz
Anomaly detection| Scikit-learn
AI integration| OpenAI-compatible APIs and provider SDKs
Data processing| Pandas
File formats| CSV and JSON

9.2 Logical Architecture

Presentation Layer

Projects, investigations, dashboards, data tables, graph explorer and AI interface.

Application Layer

Project management, ingestion, entity resolution, graph analytics, anomaly detection and report generation.

Intelligence Layer

AI agent, tool execution, investigation planning and evidence retrieval.

Data Layer

SQLite database, original source files, imported records, relationships, notes, merges, conversations and audit history.

9.3 Data Model

Core database objects should include:

- Projects.
- Investigations.
- Source Files.
- Source Records.
- Entities.
- Relationships.
- Investigation Entity Merges.
- Analyst Notes.
- AI Conversations.
- AI Messages.
- Findings.
- Reports.
- Audit Events.

The data model must preserve project-level information while associating analytical decisions with the appropriate investigation.

---

10. Scope and Development Priorities

Phase 1 — Core Application

Priority: Essential

- Projects.
- Investigations.
- Database persistence.
- CSV and JSON ingestion.
- Entity creation.
- Relationship creation.
- Basic provenance.

Phase 2 — Investigation and Graph Intelligence

- Entity resolution.
- Investigation-specific merges.
- Unmerging.
- Graph Explorer.
- Path analysis.
- Graph filters.
- Community detection.
- Centrality.

Phase 3 — Analytical Intelligence

- Transaction anomaly detection.
- Frequency analysis.
- Temporal analysis.
- Behavioural deviations.
- Network anomaly detection.
- Cross-investigation analysis.

Phase 4 — AI Investigator

- Provider configuration.
- Tool-calling compatibility tests.
- Multi-step agent.
- Project-wide data exploration.
- Cross-investigation discovery.
- Investigation-specific chat history.
- Analyst-note retrieval.

Phase 5 — Evidence and Reporting

- Enhanced provenance.
- Evidence viewer.
- Transformation history.
- Evidence-backed findings.
- Report generation.
- Export functionality.
- Project-wide audit logs.

Phase 6 — Validation and Deployment

- Functional testing.
- Performance testing.
- AI reliability testing.
- Error handling.
- UI refinement.
- Local deployment validation.
- Cloud deployment evaluation.

---

11. Out of Scope

The initial product is not intended to provide:

- Direct access to police or government databases.
- Automatic access to banking or telecommunications records.
- Real-time surveillance.
- Facial recognition.
- Automatic identification of criminals.
- Legally certified evidence management.
- Enterprise-scale distributed infrastructure.
- Production-grade multi-user authentication.
- Automated law-enforcement decisions.
- Autonomous execution of destructive investigative operations.

These capabilities would require additional infrastructure, authorisation, safeguards and validation.

---

12. Risks and Mitigation

Risk| Potential Impact| Mitigation
Poor source-data quality| Incorrect entities and relationships| Data validation and mapping
False entity matches| Incorrect identity consolidation| Analyst review and reversible merges
Missing relationships| Incomplete investigations| Configurable graph exploration and validation
AI hallucinations| Unsupported findings| Tool-grounded responses and evidence references
AI provider limitations| Failed investigations| Compatibility tests and provider fallback
Large datasets| High memory usage| Graph limits and progressive exploration
Incorrect anomaly interpretation| False suspicion| Explainable anomaly outputs
Lost provenance| Reduced trust in findings| Original-file preservation and source references
Cross-investigation contamination| Incorrect analytical decisions| Investigation-scoped state and testing

---

13. Testing and Acceptance Strategy

The platform should be tested using controlled datasets containing known entities, relationships, duplicates, anomalies and cross-investigation connections.

Functional Tests

- Create and rename projects.
- Create and rename investigations.
- Import CSV and JSON files.
- Validate source-record references.
- Create entities and relationships.
- Merge and unmerge entities.
- Confirm investigation isolation.
- Explore graph paths.
- Filter relationships.
- Retrieve analyst notes.
- Generate reports.

AI Tests

The AI investigator should be evaluated using predefined questions with known answers.

Tests should measure:

- Entity discovery accuracy.
- Relationship discovery accuracy.
- Path discovery accuracy.
- Cross-investigation discovery accuracy.
- Correct tool selection.
- Multi-step investigation completion.
- Source citation accuracy.
- Unsupported claim frequency.

Performance Tests

Test progressively larger datasets and measure:

- Import duration.
- Database query performance.
- Graph traversal time.
- Memory consumption.
- AI response time.

Release Acceptance

The product should not be considered ready for demonstration until the complete workflow succeeds:

Import → Validate → Model → Resolve → Explore → Analyse → Investigate with AI → Verify Evidence → Generate Report.

---

14. Key Product Differentiators

The following capabilities should define Meow Meow:

1. Investigation-specific entity resolution: Different investigations can maintain different identity decisions over shared source data.

2. Cross-investigation intelligence: The AI investigator can explore the entire project's dataset and identify connections across investigations.

3. Evidence-oriented analysis: Analytical findings can be traced back to their supporting source records.

4. Agentic investigation: AI can plan and execute multiple analytical operations using controlled application tools.

5. Integrated graph intelligence: Entity relationships, graph analytics and anomaly detection operate within the same investigative environment.

6. Lightweight architecture: The platform aims to deliver these capabilities without requiring enterprise-scale infrastructure.

---

15. Final Product Definition

Meow Meow is an AI-assisted investigative intelligence platform that transforms structured datasets into connected investigative environments.

It enables analysts to import information, resolve entities, explore relationships, identify unusual patterns, discover cross-investigation connections and use agentic AI to conduct evidence-supported investigations.

The platform's central principle is that analytical conclusions should remain connected to their underlying data.

Product Vision: Turn disconnected data into connected intelligence, and connected intelligence into traceable investigative findings.