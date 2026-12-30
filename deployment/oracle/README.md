# DOC.ai on Oracle Always Free

Deployment status: DOC.ai's dedicated VCN, internet gateway, regional public subnet and default internet route have been created and verified available. Browser access is working after the user changed the Oracle permission. The VM is configured in the console but **not created**; SSH credential setup and final submission are pending the user's manual action. See [provisioning record](provisioning.json).

Use a dedicated Ubuntu ARM VM within your Oracle account's actual Always Free allowance. Current Oracle documentation describes up to 2 OCPUs and 12 GB RAM for Always Free tenancies. Confirm the console labels the requested instance, disk, and networking as free before creating anything. Capacity is regional; idle free instances can be reclaimed. Keep backups in Supabase and verify your account's quota.

## Server preparation

1. Create the VM if needed. Keep port 22 limited to your IP. Allow TCP 80/443 and optionally UDP 443 in the Oracle network rules and host firewall.
2. Install Docker Engine and the Compose plugin from the official Docker Ubuntu repository. See https://docs.docker.com/engine/install/ubuntu/. Do not run this stack inside another application's directory or reuse its volumes.
3. Extract a source-only DOC.ai release to `/opt/docai`. Never copy the local developer corpus or entire Documents folder.
4. Point a hostname at the VM. If you have no domain, an IP-based hostname such as `doc-ai.<PUBLIC_IP>.sslip.io` may be used after verifying it resolves to the VM; availability and TLS issuance are not guaranteed.
5. Copy `deployment/oracle/.env.example` to `deployment/oracle/.env`. Set the public hostname and DOC.ai's publishable key. Provision the approved model-provider key separately in a server secret file. Keep it out of source, shell command history, and logs. Make the secret readable by the `docintel` container user without making it public (for example, root-owned directory mode 0700, file owned by the container UID with mode 0400). Confirm the container UID after building.

## Start

From `/opt/docai`:

```sh
docker compose --env-file deployment/oracle/.env -f deployment/oracle/compose.yaml config --quiet
docker compose --env-file deployment/oracle/.env -f deployment/oracle/compose.yaml up --build -d
```

The only published ports are the HTTPS proxy's 80/443. Ollama and the Python API remain on the Docker network. Caddy obtains TLS certificates and forwards SSE without buffering. Supabase mode is explicitly enabled; missing cloud settings stop startup. This stack pulls Nomic only. The hosted dropdown uses the configured UF provider for answer generation and verification; no local Qwen model is preloaded. The first embedding/reranking request can be slower while models initialize.

Configure custom SMTP or a social sign-in provider before inviting general visitors; the default Supabase sender is limited to organization-member addresses (https://supabase.com/docs/guides/auth/auth-smtp). Set the Supabase Auth Site URL and allowed redirect URLs to the final public HTTPS origin in **DOC.ai**, not another project. Keep email confirmation enabled. Never disable RLS or make the document bucket public to fix a permissions error.

## Verify before sharing

- `/healthz` responds over HTTPS; a signed-out `/v1/documents` returns 401.
- Create and verify your account, upload a small non-sensitive document, and ask a question.
- Confirm a streamed draft appears before checks finish, and citation results and PDF highlights work.
- A second account cannot list or open the first account's originals or extracted text, or reuse its answer cache.
- Restart the API and confirm originals and indexed passages restore from Supabase.
- Confirm no developer library appears in the hosted workspace.

The session uses HttpOnly, Secure, SameSite cookies; a browser must use HTTPS. Do not advertise the raw Supabase API endpoint as the app URL.

## Updates

```sh
docker compose --env-file deployment/oracle/.env -f deployment/oracle/compose.yaml up --build -d api proxy
```

Do not use `down -v`: model caches and index caches are named volumes. Keep one API worker and one replica. The demo limits active cached libraries per process (default eight), ingestions per user (five/minute), questions per user (12/minute), 25 documents and 5,000 chunks per library. These are demo controls, not a distributed production quota system. Inactive users currently require a process restart to reclaim cached library slots.

Supabase originals and processed records are private and durable. A failed upload/database save does not acknowledge or retain a local indexed document; an unreferenced private storage object may remain if metadata persistence failed and should be cleaned up by an operator. External model budget and permitted UF usage are separate from Oracle/Supabase hosting.

Reference: https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
