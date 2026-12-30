# Create DOC.ai's Oracle Always Free VM

Oracle console automation was denied by the browser security policy, and no OCI CLI configuration is present on this Mac. These steps must be performed in the Oracle console by the account owner. No Oracle VM, network, firewall rule, or account setting has been changed by the assistant.

Open https://cloud.oracle.com/ and sign in. Use your tenancy's **home region**, because the Always Free allowance applies there. Keep all resources dedicated to DOC.ai. Do not edit or reuse another application's VM, network, subnet, or security list.

## 1. Dedicated network

Use **Networking → Virtual cloud networks → Start VCN Wizard → Create VCN with Internet Connectivity**. Name the new VCN `docai-vcn`. Use its new public subnet for this VM. Leave paid extras such as NAT gateways, load balancers, private endpoints, and managed databases out of this deployment. The console may vary; use its internet-connectivity workflow rather than guessing route rules.

## 2. Compute instance

Open **Compute → Instances → Create instance** and set:

| Setting | Value |
| --- | --- |
| Name | `doc-ai-backend` |
| Region | Your tenancy's home region |
| Image | Canonical Ubuntu 24.04 LTS, ARM/aarch64, Always Free eligible |
| Shape | `VM.Standard.A1.Flex`, Always Free eligible |
| OCPUs | `2`, only if that allowance remains available |
| Memory | `12 GB`, only if that allowance remains available |
| Capacity | On-demand; no capacity reservation or dedicated host |
| Network | New `docai-vcn` and its public subnet |
| Public IPv4 | Assign one to this VM |
| Boot volume | `50 GB`, within the account's remaining Always Free block-volume allowance |
| Extra disks / backup policies / paid image licenses | None |

The current Oracle docs give Always Free tenancies a combined 2 OCPU / 12 GB ARM allowance and 200 GB of eligible block storage. This is an account-wide allowance, not per VM. If another resource already consumes it, do not resize, stop, delete, or reconfigure that resource; pause and review the available quota. Do not assume trial credits mean a resource is Always Free. Proceed only when the requested resources fit the console's Always Free eligibility and remaining allowance, without a paid commitment. If the cost summary is unclear or shows a charge, stop and review it before Create.

If A1 capacity is unavailable, try a different availability domain in the same home region. Do not switch to a paid shape. A 1 GB micro VM is too small for the current Nomic/reranker stack.

## 3. SSH key

Choose **Generate a key pair for me**, download the private key to a known location on your Mac, and keep it private. Do not paste it into chat or add it to GitHub. If the console requires you to save the public key too, save that file as well. Complete the creation workflow after reviewing free eligibility.

Ubuntu normally uses the SSH username `ubuntu`. Wait for the VM to reach **Running**, then open its details to obtain the **public IPv4** and confirm the image and username.

## 4. Network access

In the security list or network security group attached **only to docai-vcn's public subnet / this VM**:

- Allow TCP 22 from your current public IP as a `/32` CIDR for SSH.
- Allow TCP 80 and TCP 443 from `0.0.0.0/0` for the public website and HTTPS certificate issuance.
- UDP 443 is optional for HTTP/3.
- Do not expose ports 8000, 8100, 8001, 11434, or 18134.

The host firewall also needs matching web access when deploying Docker. Do not change another application's security lists, shared firewall configuration, or public access.

## 5. Return connection details

Send these values; never send private-key contents:

```text
Public IP: <VM public IPv4>
SSH username: ubuntu
Private key file on my Mac: /Users/srijachowdarychava/Downloads/<downloaded-key-file>
```

The assistant can then verify SSH access, install Docker using the official Ubuntu repository, transfer only DOC.ai's source release, provision its runtime secret, deploy `docai-cloud`, configure HTTPS, and check the public service. Public visitor sign-ups additionally require Supabase SMTP or social-login configuration. Until these steps finish, the app has no public URL.

References:
- https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
- https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/launchinginstance.htm
