# Runout Records

A demo vinyl store for learning AWS secure systems design. Stage 1 runs everything on one EC2 instance.

```
Browser --HTTPS--> Caddy (80/443) --> gunicorn/Django (127.0.0.1:8000) --> PostgreSQL (127.0.0.1:5432)
                     |
                     +--> static files and album covers on local disk
```

| Path | Contents |
|---|---|
| `store/` | The application: models, cart, checkout, login throttling, templates, tests |
| `config/settings.py` | Settings, read from environment variables |
| `deploy/setup.sh` | Installs or updates the server |
| `deploy/runout.service` | systemd unit for the app |
| `deploy/Caddyfile` | TLS and reverse proxy |

## Run it locally

Needs Python 3.12 or newer. Uses SQLite, so there is no database to install.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
export DEBUG=1                   # Windows PowerShell: $env:DEBUG = "1"
python manage.py migrate
python manage.py seed
python manage.py runserver
```

Open http://127.0.0.1:8000. Run the tests with `python manage.py test`. Two tests need PostgreSQL row locks and are skipped on SQLite.

## Deploy to EC2

### 1. Put the code on GitHub

Create an empty public repository. It is safe to make public: secrets are generated on the server and never enter the repo.

```bash
git init -b main
git add .
git commit -m "Stage 1: single instance"
git remote add origin https://github.com/YOUR_NAME/runout.git
git push -u origin main
```

### 2. Create the AWS resources

Use one region throughout.

1. **IAM role.** IAM > Roles > Create role > AWS service > EC2. Attach `AmazonSSMManagedInstanceCore`. Name it `runout-ec2`.
2. **Security group.** EC2 > Security Groups > Create, in the default VPC. Name it `runout-web`. Inbound: HTTP (80) and HTTPS (443) from `0.0.0.0/0`. Do not add SSH (22) or PostgreSQL (5432). Leave outbound as it is.
3. **Instance.** EC2 > Launch instance:
   - Name: `runout`
   - AMI: Ubuntu Server 24.04 LTS, 64-bit (x86)
   - Type: `t3.micro`
   - Key pair: proceed without one
   - Network: default VPC, auto-assign public IP on, existing security group `runout-web`
   - Storage: 16 GiB gp3, encrypted (under the advanced storage settings)
   - Advanced details: IAM instance profile `runout-ec2`, metadata version "V2 only"
4. **Elastic IP.** EC2 > Elastic IPs > Allocate, then Associate it with the instance. Do this before step 3 below, because the site address is built from it.

### 3. Install

Wait a few minutes, then select the instance > Connect > Session Manager > Connect.

```bash
sudo git clone https://github.com/YOUR_NAME/runout.git /opt/runout
sudo bash /opt/runout/deploy/setup.sh
```

It prints the site address, such as `https://203-0-113-10.sslip.io`. sslip.io is a free DNS service that resolves that name to the IP inside it, so you get a real certificate without buying a domain.

If you own a domain, point an A record at the Elastic IP and pass the name instead:

```bash
sudo bash /opt/runout/deploy/setup.sh shop.example.com
```

### 4. Create an admin

```bash
sudo runout-manage createsuperuser
```

Then log in at `/admin/` to edit albums, prices and stock.

## Day to day

| Task | Command |
|---|---|
| Deploy a change | `sudo git -C /opt/runout pull && sudo bash /opt/runout/deploy/setup.sh` (add your domain if you use one) |
| App logs | `sudo journalctl -u runout -f` |
| Web server and certificate logs | `sudo journalctl -u caddy -f` |
| Database shell | `sudo -u postgres psql runout` |
| Status | `systemctl status runout caddy postgresql` |

## Troubleshooting

- **Session Manager is greyed out:** check that the role is attached and the instance has a public IP. Give it five minutes, or reboot it.
- **Certificate warning or no HTTPS:** check that ports 80 and 443 are open, then read the Caddy log. Everyone using sslip.io shares Let's Encrypt's weekly limit for that name. If the log mentions `rateLimited`, wait or use your own domain.
- **"Bad Request (400)":** you are visiting an address other than the one passed to `setup.sh`. Opening the bare IP will not work.

## Clean up

Terminate the instance, then **release the Elastic IP**, which is billed even when unattached. Terminating deletes the database. There are no backups at this stage.
