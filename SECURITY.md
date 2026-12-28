# Security

Briefgate is a demo that runs on 1 computer. This page covers what it protects against, how, and what's still open.

## Protections

| Risk | What stops it | Test |
|---|---|---|
| A brief or opinion contains hidden instructions for the AI | Case lookup, quote matching and passage checks are plain code. The only tools an agent gets are 2 read-only archive lookups. No agent can edit the brief or sign off | `test_a_fooled_model_still_cannot_clear_an_invented_case` |
| The AI invents evidence | A passage has to be in the opinion word for word. After 2 misses, it goes to a person | `test_a_made_up_passage_never_clears_anything` |
| Runaway spending | The worst-case cost is set aside under a file lock before each call. A call that could pass the cap is refused | `test_cap_blocks_before_calling` |
| The API key leaks | It's read from `.env`, which git ignores. The tool server runs as a separate process and never gets it. Error details go to the server log, away from the board | `test_mcp_server_checks_cases_and_has_no_key`, `test_errors_on_the_board_do_not_leak_details` |
| A pasted brief gets committed | Live runs write only to `runs/`, which git ignores | `test_live_replies_stay_out_of_the_repo` |
| Another website drives the local server | It listens on 127.0.0.1 only, checks the Host header, and accepts JSON only, so a cross-site form can't post to it | `test_rejects_other_hosts_and_forms` |
| Text from a brief or the AI runs as code on the page | Text is escaped, and the content security policy allows only the page's own script, by hash | `test_page_only_runs_its_own_script` |
| A citation steers a download or a file path | The host is fixed, reporters come from a list, volumes are integers and file names are checked | `test_archive_file_names_cannot_leave_the_cache` |

## Still open

- **No sign-in.** The role picker is for the demo. Don't put this on a network.
- **Live sends the brief's text to Anthropic's API,** and citations to static.case.law. Don't paste anything confidential or privileged.
- **Files in `runs/` aren't encrypted.** They hold the current brief, model replies and traces until you delete the folder.
- **A fooled model can still misjudge a real case.** Lookups can't catch that. The partner's review does.
- The page loads 2 fonts from Google. Without internet it falls back to system fonts.

## Reporting a problem

Use **Report a vulnerability** on this repository's Security tab. Please leave out any client or case information.
