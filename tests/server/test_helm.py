"""The Helm chart (deploy/helm/opendmt3) as Helm reads it: it lints clean, it renders with its defaults and with every
optional part on, each part says what it should, its version is the server's, and every value the templates read is
in values.yaml. The kind test (deploy/kind/up.sh) installs it on a cluster; these need Helm alone, and are skipped
without it."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from opendmt3 import __version__

# The repository's top folder (this file is in tests/server/).
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHART = os.path.join(ROOT, "deploy", "helm", "opendmt3")
# The kind test's own script (it installs the chart on a cluster of its own).
KIND_UP = os.path.join(ROOT, "deploy", "kind", "up.sh")
HELM = shutil.which("helm")
# Every optional part on: the first account from the chart's Secret, an Ingress with HTTPS, a NodePort, a proxy.
EVERYTHING = ["admin.enabled=true", "admin.password=abc12345", "ingress.enabled=true", "ingress.host=dmt.example.org",
              "ingress.tls[0].secretName=dmt3-tls", "ingress.tls[0].hosts[0]=dmt.example.org",
              "game.service.type=NodePort", "game.service.nodePort=30725", "proxy=10.244.0.0/16",
              "siteAddress=https://dmt.example.org/"]


# The values the releases before this one were installed with (each release's own values.yaml): `helm upgrade
# --reuse-values` renders this chart with them.
EARLIER = os.path.join(ROOT, "tests", "fixtures", "helm")


# Two made-up sign-in providers as an owner's values file gives them: a directory with lists of addresses and groups,
# a number and a yes, and an OpenID Connect provider; their secrets in the chart's own Secret.
SIGN_IN_VALUES = """signIn:
  providers:
    - key: corp-ad
      kind: ldap
      name: Corp AD
      urls: [ldaps://dc1.corp.example, ldaps://dc2.corp.example]
      base: DC=corp,DC=example
      bind: CN=svc-opendmt3,OU=Services,DC=corp,DC=example
      admins: ["CN=DJ Admins,OU=Groups,DC=corp,DC=example"]
      check_minutes: 30
      admin: true
      secrets: [bind_password]
    - key: campus
      kind: oidc
      name: Campus SSO
      issuer: https://sso.campus.example/realms/arcade
      client_id: opendmt3
      secrets: [client_secret]
  secrets:
    corp-ad.bind_password: made-up-bind
    campus.client_secret: made-up-client
"""


def helm(*args):
    """Helm's output for these arguments; a failure is the test's failure, with what Helm said."""
    done = subprocess.run([HELM, *args], capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError("helm %s: %s" % (" ".join(args), done.stderr or done.stdout))
    return done.stdout


def render(*values):
    """The chart rendered for a release named dmt3, with these --set values."""
    args = ["template", "dmt3", CHART]
    for value in values:
        args += ["--set", value]
    return helm(*args)


def kinds(text):
    """The kinds of the objects a rendering makes, in order."""
    return re.findall(r"^kind: (\w+)$", text, re.M)


class ChartFileTest(unittest.TestCase):
    """What needs no Helm: the chart's version and the values its templates read."""

    def read(self, *parts):
        with open(os.path.join(CHART, *parts), encoding="utf-8") as f:
            return f.read()

    def test_the_chart_and_the_server_have_one_version(self):
        chart = self.read("Chart.yaml")
        self.assertIn("\nversion: %s\n" % __version__, chart)
        self.assertIn('\nappVersion: "%s"\n' % __version__, chart)

    def test_every_value_the_templates_read_is_in_values_yaml(self):
        values = self.read("values.yaml")
        # The top keys values.yaml has (lines that start a key at no indent).
        tops = set(re.findall(r"^([A-Za-z]\w*):", values, re.M))
        read = set()
        for name in os.listdir(os.path.join(CHART, "templates")) + ["tests/" + n for n in
                                                                    os.listdir(os.path.join(CHART, "templates",
                                                                                            "tests"))]:
            if name.endswith((".yaml", ".tpl", ".txt")):
                read |= set(re.findall(r"\.Values\.([A-Za-z]\w*)", self.read("templates", name)))
        self.assertFalse(read - tops, "read by the templates, missing from values.yaml")


@unittest.skipUnless(HELM, "needs helm")
class ChartTest(unittest.TestCase):

    def test_it_lints_clean_with_its_defaults_and_with_every_part_on(self):
        helm("lint", "--strict", CHART)
        args = ["lint", "--strict", CHART]
        for value in EVERYTHING:
            args += ["--set", value]
        helm(*args)

    def test_an_update_that_reuses_an_earlier_releases_values_makes_what_the_defaults_make(self):
        # REPO-122: `helm upgrade --reuse-values`, as the guide says and the one before it said: this chart with the
        # earlier release's values, the ones added since missing. Before, a template failed on the first of them
        # ("nil pointer evaluating interface {}.enabled") and the server could not be updated.
        earlier = sorted(os.listdir(EARLIER))
        self.assertIn("values-0.5.0.yaml", earlier)
        self.assertIn("values-0.6.0.yaml", earlier)
        for name in earlier:
            copy = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, copy)
            chart = os.path.join(copy, "opendmt3")
            shutil.copytree(CHART, chart)
            shutil.copyfile(os.path.join(EARLIER, name), os.path.join(chart, "values.yaml"))
            for values in ([], EVERYTHING, ["metrics.enabled=true", "metrics.serviceMonitor.enabled=true"],
                           ["database.url=postgresql://odt3@db/odt3", "database.existingSecret=db"],
                           # (A Secret of the owner's: the chart's own password is another at each rendering.)
                           ["layout=split", "database.url=postgresql://odt3@db/odt3", "cache.valkey.enabled=true",
                            "cache.existingSecret=ours"]):
                args = [word for value in values for word in ("--set", value)]
                with self.subTest(values=name, given=values):
                    # The notes are rendered too (not printed): a value they lack fails here as a template's does.
                    self.assertEqual(helm("template", "dmt3", chart, *args), helm("template", "dmt3", CHART, *args))

    def test_the_defaults_make_one_server_its_volume_and_four_services(self):
        text = render()
        # The game's, the site's, the admin pages' and the operations port's Services.
        self.assertEqual(sorted(kinds(text)), ["Deployment", "PersistentVolumeClaim", "Pod", "Service", "Service",
                                               "Service", "Service"])
        # One server, the old pod gone before the new one starts: SQLite on one volume.
        self.assertIn("replicas: 1", text)
        self.assertIn("type: Recreate", text)
        # The image of the chart's own version, run as its own user.
        self.assertIn("image: ghcr.io/kanggu12/opendmt3-server:%s" % __version__, text)
        self.assertIn("runAsUser: 4725", text)
        self.assertIn("fsGroup: 4725", text)
        # The game's port outside the cluster with each cabinet's own address; the site inside it.
        self.assertIn("type: LoadBalancer", text)
        self.assertIn("externalTrafficPolicy: Local", text)
        self.assertIn("type: ClusterIP", text)
        # The probes ask the operations port (live never the database, ready the database and the game); the start's
        # the site's /health; no first account, no Ingress, no Secret without being asked.
        self.assertIn("path: /health/live", text)
        self.assertIn("path: /health/ready", text)
        self.assertIn("path: /health\n", text)
        self.assertNotIn("OPENDMT3_METRICS", text)
        self.assertNotIn("first-account", text)
        # The volume stays when the chart is uninstalled.
        self.assertIn("helm.sh/resource-policy: keep", text)

    def test_the_metrics_turn_on_with_their_token_and_their_service_monitor(self):
        # OPS-08
        text = render("metrics.enabled=true", "metrics.token=Tok-Made-Up-2", "metrics.serviceMonitor.enabled=true",
                      "metrics.serviceMonitor.labels.release=prom")
        self.assertIn("ServiceMonitor", kinds(text))
        self.assertIn("Secret", kinds(text))
        self.assertIn('name: OPENDMT3_METRICS\n              value: "1"', text)
        # The token reaches the server from the Secret, never as a value in the pod's spec.
        self.assertEqual(text.count("Tok-Made-Up-2"), 1)
        self.assertIn("name: dmt3-opendmt3-metrics\n                  key: token", text)
        monitor = text[text.index("kind: ServiceMonitor"):]
        self.assertIn("release: prom", monitor)
        self.assertIn("app.kubernetes.io/component: ops", monitor)
        self.assertIn("type: Bearer", monitor)
        # The owner's own Secret instead: no Secret of the chart's, the same name in both places.
        text = render("metrics.enabled=true", "metrics.existingSecret=mine", "metrics.serviceMonitor.enabled=true")
        self.assertNotIn("kind: Secret", text)
        self.assertEqual(text.count("name: mine"), 2)
        # A ServiceMonitor asked for with the metrics off: none (there would be nothing to read).
        self.assertNotIn("ServiceMonitor", kinds(render("metrics.serviceMonitor.enabled=true")))

    def test_the_trusted_authorities_and_the_database_servers_secrets_are_mounted_files(self):
        # TRUST-11
        pem = "-----BEGIN CERTIFICATE-----\\nMADEUP\\n-----END CERTIFICATE-----\\n"
        text = render("trust.ca=" + pem)
        self.assertIn("ca.crt:", text)
        self.assertIn("name: OPENDMT3_TRUST_CA_FILE\n              value: /etc/opendmt3/trust/ca.crt", text)
        self.assertIn("secretName: dmt3-opendmt3-trust", text)
        self.assertIn("checksum/secrets:", text)
        # The owner's own Secret: no Secret of the chart's, the same name mounted.
        text = render("trust.existingSecret=our-ca")
        self.assertNotIn("kind: Secret", text)
        self.assertIn("secretName: our-ca", text)
        # The database server: its address in the environment, its password and its client pair as files, read only.
        text = render("database.url=postgresql://opendmt3@db:5432/opendmt3?tls=verify", "database.existingSecret=db-pw",
                      "database.clientSecret=db-client")
        self.assertIn('name: OPENDMT3_DATABASE\n              value: "postgresql://opendmt3@db:5432/opendmt3?tls=verify"',
                      text)
        self.assertIn("name: OPENDMT3_DB_PASSWORD_FILE\n              value: /etc/opendmt3/database/password", text)
        self.assertIn("name: OPENDMT3_DB_TLS_KEY_FILE\n              value: /etc/opendmt3/database-client/tls.key", text)
        self.assertIn("secretName: db-client", text)
        self.assertEqual(text.count("readOnly: true"), 2)
        self.assertEqual(text.count("defaultMode: 0440"), 2)
        # Nothing of it without the values.
        text = render()
        self.assertNotIn("OPENDMT3_TRUST_CA_FILE", text)
        self.assertNotIn("OPENDMT3_DATABASE", text)

    def test_every_part_on_adds_the_account_the_ingress_and_the_arguments(self):
        text = render(*EVERYTHING)
        self.assertEqual(sorted(kinds(text)), ["Deployment", "Ingress", "PersistentVolumeClaim", "Pod", "Secret",
                                               "Service", "Service", "Service", "Service"])
        self.assertIn("name: first-account", text)
        # The password reaches the init container from the Secret, never in its command.
        self.assertIn("secretKeyRef:", text)
        self.assertNotIn("abc12345\n          ", text.split("kind: Deployment", 1)[1])
        self.assertIn("- --site-address\n            - \"https://dmt.example.org/\"", text)
        self.assertIn("- --proxy\n            - \"10.244.0.0/16\"", text)
        self.assertIn("nodePort: 30725", text)
        self.assertIn("secretName: dmt3-tls", text)
        self.assertIn('host: "dmt.example.org"', text)

    def test_an_account_without_a_password_is_refused_at_install(self):
        done = subprocess.run([HELM, "template", "dmt3", CHART, "--set", "admin.enabled=true"], capture_output=True,
                              text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("admin.password or admin.existingSecret", done.stderr)

    def test_the_split_makes_a_deployment_a_service_on_a_database_server(self):
        # SPLIT-14: layout split, three Deployments, each its role, its own port and the operations port, its startup
        # asked there; each Service its role's pods; a ReadWriteOnce claim keeps them on one node, ReadWriteMany lets
        # them spread; with no database server named, refused at install.
        done = subprocess.run([HELM, "template", "dmt3", CHART, "--set", "layout=split"], capture_output=True,
                              text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("layout: split runs on a database server: set database.url or database.existingSecret",
                      done.stderr)
        out = render("layout=split", "database.url=postgresql://odt3@db.example:5432/odt3")
        deployments = [d for d in out.split("\n---") if "\nkind: Deployment" in d]
        self.assertEqual([re.search(r"\n  name: (\S+)", d).group(1) for d in deployments],
                         ["dmt3-opendmt3-game", "dmt3-opendmt3-site", "dmt3-opendmt3-admin"])
        for d, role, port in zip(deployments, ("game", "site", "admin"), (4725, 4730, 4731)):
            self.assertIn('- name: OPENDMT3_ROLE\n              value: "%s"' % role, d)
            self.assertEqual(sorted(int(p) for p in re.findall(r"containerPort: (\d+)", d)), sorted([port, 4729]))
            self.assertIn("app.kubernetes.io/component: %s" % role, d)
            self.assertIn("podAffinity", d)
            self.assertNotIn("path: /health\n", d)
        services = [s for s in out.split("\n---") if "\nkind: Service" in s]
        for role in ("game", "site", "admin"):
            [service] = [s for s in services if "\n  name: dmt3-opendmt3-%s\n" % role in s]
            self.assertIn("    app.kubernetes.io/component: %s\n" % role, service.split("selector:")[1])
        # A ReadWriteMany claim: the pods may spread.
        self.assertNotIn("podAffinity", render("layout=split", "database.url=postgresql://odt3@db.example:5432/odt3",
                                               "persistence.accessMode=ReadWriteMany"))
        # The one pod (the default) is as before: no role, no component.
        self.assertNotIn("OPENDMT3_ROLE", render())

    def test_a_splits_pods_stay_on_one_node_beside_the_owners_affinity_and_share_one_volume(self):
        # SPLIT-33: the owner's affinity and the split's own rule, both (before, the owner's took its place, and two of
        # the three pods waited forever for a volume another node held); a volume the three cannot share is refused.
        split = ["layout=split", "database.url=postgresql://odt3@db.example:5432/odt3"]
        theirs = ["affinity.nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution.nodeSelectorTerms[0]"
                  ".matchExpressions[0].key=disk",
                  "affinity.podAffinity.requiredDuringSchedulingIgnoredDuringExecution[0].topologyKey=rack"]
        out = render(*split, *theirs)
        pods = [d.split("\n      affinity:\n")[1] for d in out.split("\n---") if "OPENDMT3_ROLE" in d]
        self.assertEqual(len(pods), 3)
        for affinity in pods:
            self.assertIn("key: disk", affinity)
            self.assertIn("topologyKey: rack", affinity)
            self.assertIn("topologyKey: kubernetes.io/hostname", affinity)
            self.assertEqual(affinity.count("requiredDuringSchedulingIgnoredDuringExecution:"), 2)
        # One pod, or a volume each node mounts: the owner's alone.
        for values in (theirs, split + theirs + ["persistence.accessMode=ReadWriteMany"]):
            out = render(*values)
            self.assertIn("topologyKey: rack", out)
            self.assertNotIn("kubernetes.io/hostname", out)
        for values, said in ((["persistence.enabled=false"], "leave persistence.enabled true"),
                             (["persistence.accessMode=ReadWriteOncePod"], "set persistence.accessMode to ReadWriteOnce")):
            with self.assertRaisesRegex(AssertionError, said):
                render(*split, *values)

    def test_the_notes_name_the_deployment_the_commands_run_in(self):
        # SPLIT-34: NOTES.txt as an install prints it (as an object of a copy of the chart: Helm prints the notes only
        # where it reaches a cluster): the one pod's Deployment, and apart the admin service's (before, one a split
        # does not have).
        copy = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, copy)
        chart = os.path.join(copy, "opendmt3")
        shutil.copytree(CHART, chart)
        with open(os.path.join(chart, "templates", "seen.yaml"), "w", encoding="utf-8") as f:
            f.write('kind: Notes\ntext: |\n{{ include (print $.Template.BasePath "/NOTES.txt") . | indent 2 }}\n')
        for values, name in (([], "dmt3-opendmt3"),
                             (["layout=split", "database.url=postgresql://odt3@db/odt3"], "dmt3-opendmt3-admin")):
            args = [word for value in values for word in ("--set", value)]
            notes = helm("template", "dmt3", chart, "-s", "templates/seen.yaml", *args)
            self.assertEqual(re.findall(r"exec (?:-i )?deploy/(\S+) -c server", notes), [name] * 3)
            self.assertNotIn("<pod>", notes)

    def test_the_first_account_is_made_in_the_database_the_server_serves_from(self):
        # DB-25: the first account's init container takes the server's database as the server does (its address,
        # the password and the client pair as files, the trusted authorities), and the server's own count of accounts
        # (--if-no-accounts), never a SQLite file's: before, it made the account in a SQLite file the server never
        # read, and a split's services ran on a database with no account.
        server = ["database.url=postgresql://opendmt3@db:5432/opendmt3", "database.existingSecret=db-pw",
                  "database.clientSecret=db-client", "trust.existingSecret=our-ca", "admin.enabled=true",
                  "admin.password=abc12345"]
        for layout in ("all", "split"):
            out = render("layout=" + layout, *server)
            deployments = [d for d in out.split("\n---") if "\nkind: Deployment" in d]
            # The admin's pod alone makes it in a split (the one pod otherwise).
            [made] = [d for d in deployments if "name: first-account" in d]
            self.assertIn("\n  name: dmt3-opendmt3%s\n" % ("-admin" if layout == "split" else ""), made)
            init = made.split("initContainers:", 1)[1].split("\n      containers:", 1)[0]
            for name, value in (("OPENDMT3_DATABASE", '"postgresql://opendmt3@db:5432/opendmt3"'),
                                ("OPENDMT3_DB_PASSWORD_FILE", "/etc/opendmt3/database/password"),
                                ("OPENDMT3_DB_TLS_CERT_FILE", "/etc/opendmt3/database-client/tls.crt"),
                                ("OPENDMT3_DB_TLS_KEY_FILE", "/etc/opendmt3/database-client/tls.key"),
                                ("OPENDMT3_TRUST_CA_FILE", "/etc/opendmt3/trust/ca.crt")):
                self.assertRegex(init, r"- name: %s\n\s+value: %s\n" % (name, re.escape(value)))
            for mount in ("/etc/opendmt3/database", "/etc/opendmt3/database-client", "/etc/opendmt3/trust"):
                self.assertIn("mountPath: %s\n              readOnly: true" % mount, init)
            self.assertIn('"--if-no-accounts"', init)
            self.assertNotIn("sqlite", init.lower())
        # SQLite (no database named): the same command, no database variable.
        init = render("admin.enabled=true", "admin.password=abc12345").split("initContainers:", 1)[1].split(
            "\n      containers:", 1)[0]
        self.assertIn('"--if-no-accounts"', init)
        self.assertNotIn("OPENDMT3_DATABASE", init)

    def test_an_owners_secret_and_claim_replace_the_charts(self):
        text = render("admin.enabled=true", "admin.existingSecret=mine", "persistence.existingClaim=my-data")
        self.assertNotIn("kind: Secret", text)
        self.assertNotIn("kind: PersistentVolumeClaim", text)
        self.assertIn("name: mine", text)
        self.assertIn("claimName: my-data", text)


    def test_the_server_knows_the_cluster_runs_it_and_its_names(self):
        # The admin's Server tab names the cluster's commands, with the release's, the Deployment's and the claim's
        # names, never ./dmt3 (web/runner.py reads these).
        server = render().split("kind: Deployment", 1)[1].split("containers:", 1)[1]
        for name, value in (("OPENDMT3_RUNNER", '"kubernetes"'), ("OPENDMT3_KUBE_RELEASE", '"dmt3"'),
                            ("OPENDMT3_KUBE_DEPLOYMENT", '"dmt3-opendmt3"'),
                            ("OPENDMT3_KUBE_CLAIM", '"dmt3-opendmt3-data"')):
            self.assertRegex(server, r"- name: %s\n\s+value: %s" % (name, re.escape(value)))
        # The namespace as the cluster gives it.
        self.assertRegex(server, r"- name: OPENDMT3_KUBE_NAMESPACE\n\s+valueFrom:\n\s+fieldRef:\n\s+fieldPath: "
                                 r"metadata.namespace")
        # The owner's claim, when one is brought; none without a volume (the data goes with the pod).
        server = render("persistence.existingClaim=my-data").split("containers:", 1)[1]
        self.assertRegex(server, r"- name: OPENDMT3_KUBE_CLAIM\n\s+value: \"my-data\"")
        self.assertNotIn("OPENDMT3_KUBE_CLAIM", render("persistence.enabled=false"))


    def test_the_admin_site_is_inside_the_cluster_unless_it_is_on_the_public_port(self):
        text = render()
        # Its own port on the server, on every address of the pod so its Service reaches it.
        server = text.split("kind: Deployment", 1)[1].split("containers:", 1)[1]
        self.assertRegex(server, r"- name: admin\n\s+containerPort: 4731")
        self.assertRegex(server, r"- name: OPENDMT3_ADMIN_HOST\n\s+value: \"0.0.0.0\"")
        # A Service of its own, inside the cluster only, whatever type the site's Service is.
        admin = [doc for doc in text.split("\n---") if "name: dmt3-opendmt3-admin\n" in doc]
        self.assertEqual(len(admin), 1)
        self.assertIn("type: ClusterIP", admin[0])
        self.assertIn("targetPort: admin", admin[0])
        self.assertNotIn("nodePort", render("site.service.type=NodePort", "site.service.nodePort=30730").split(
            "name: dmt3-opendmt3-admin", 1)[1].split("\n---")[0])
        # The site's port never serves the admin pages unless asked (a single Ingress for both).
        self.assertNotIn("--admin-on-site-port", text)
        self.assertIn("- --admin-on-site-port", render("admin.onPublicPort=true"))
        # The way in from the owner's PC, in the notes (helm prints them after an install; read as the chart has them).
        with open(os.path.join(CHART, "templates", "NOTES.txt"), encoding="utf-8") as f:
            notes = f.read()
        self.assertIn('port-forward svc/{{ include "opendmt3.fullname" . }}-admin 4731:{{ .Values.admin.service.port }}',
                      notes)
        self.assertIn("http://127.0.0.1:4731/", notes)

    def test_the_sign_in_providers_are_the_deployments_and_their_secrets_files(self):
        # SIGN-54
        from opendmt3.server.services import providers as pv
        made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, made)
        values = os.path.join(made, "values.yaml")
        with open(values, "w", encoding="utf-8") as f:
            f.write(SIGN_IN_VALUES)
        helm("lint", "--strict", CHART, "-f", values)
        text = helm("template", "dmt3", CHART, "-f", values)
        deployment = next(d for d in text.split("\n---") if "kind: Deployment" in d)
        # Each variable's value as Helm quoted it (JSON reads its quoting), a file's path as it is.
        env = {name: json.loads(value) if value.startswith('"') else value for name, value in re.findall(
            r"- name: (OPENDMT3_SIGNIN_\w+)\n\s+value: (.+)", deployment)}
        # The list in its order, each field as its variable: addresses one line, groups as JSON, a number and a yes.
        self.assertEqual(env["OPENDMT3_SIGNIN_PROVIDERS"], "corp-ad,campus")
        self.assertEqual(env["OPENDMT3_SIGNIN_CORP_AD_URLS"], "ldaps://dc1.corp.example ldaps://dc2.corp.example")
        self.assertEqual(json.loads(env["OPENDMT3_SIGNIN_CORP_AD_ADMINS"]),
                         ["CN=DJ Admins,OU=Groups,DC=corp,DC=example"])
        self.assertEqual((env["OPENDMT3_SIGNIN_CORP_AD_CHECK_MINUTES"], env["OPENDMT3_SIGNIN_CORP_AD_ADMIN"]),
                         ("30", "true"))
        # Each secret a file of the Secret's, mounted read only, readable by the server alone; never in the pod's spec.
        self.assertEqual(env["OPENDMT3_SIGNIN_CORP_AD_BIND_PASSWORD_FILE"],
                         "/etc/opendmt3/sign-in/corp-ad.bind_password")
        self.assertEqual(env["OPENDMT3_SIGNIN_CAMPUS_CLIENT_SECRET_FILE"], "/etc/opendmt3/sign-in/campus.client_secret")
        self.assertNotIn("made-up", deployment)
        self.assertRegex(deployment, r"- name: sign-in\n\s+mountPath: /etc/opendmt3/sign-in\n\s+readOnly: true")
        self.assertRegex(deployment, r"- name: sign-in\n\s+secret:\n\s+secretName: dmt3-opendmt3-sign-in\n"
                                     r"\s+defaultMode: 0440")
        self.assertIn('- key: "corp-ad.bind_password"\n                path: "corp-ad.bind_password"', deployment)
        secret = next(d for d in text.split("\n---") if "name: dmt3-opendmt3-sign-in\n" in d and "kind: Secret" in d)
        self.assertIn('"corp-ad.bind_password": "made-up-bind"', secret)
        # A new secret in the values starts a new pod, which reads it at its start.
        self.assertIn("checksum/secrets:", deployment)
        # The server reads what the chart wrote: both providers whole, in order, fixed by the deployment, their
        # secrets set (the Secret's files where the pod would have them).
        files = os.path.join(made, "sign-in")
        os.mkdir(files)
        for name, value in (("corp-ad.bind_password", "made-up-bind"), ("campus.client_secret", "made-up-client")):
            with open(os.path.join(files, name), "w", encoding="utf-8") as f:
                f.write(value)
        environ = {k: v.replace("/etc/opendmt3/sign-in", files) for k, v in env.items()}
        data = os.path.join(made, "data")
        os.mkdir(data)
        loaded = pv.load(data, environ)
        self.assertEqual([(c.key, c.kind, c.name, c.missing, c.problem) for c in loaded],
                         [("corp-ad", "ldap", "Corp AD", [], None), ("campus", "oidc", "Campus SSO", [], None)])
        self.assertEqual(loaded[0].policy["admins"], ["CN=DJ Admins,OU=Groups,DC=corp,DC=example"])
        self.assertEqual(loaded[0].policy["check_minutes"], 30)
        shown = {p["key"]: {f["key"].rsplit(".", 1)[1]: f for f in p["fields"]}
                 for p in pv.view(data, environ)["providers"]}
        self.assertEqual(shown["corp-ad"]["urls"]["value"], "ldaps://dc1.corp.example ldaps://dc2.corp.example")
        self.assertEqual((shown["corp-ad"]["bind_password"]["set"], shown["corp-ad"]["bind_password"]["editable"]),
                         (True, False))
        self.assertEqual(shown["campus"]["client_secret"]["set"], True)
        self.assertEqual(shown["campus"]["issuer"]["editable"], False)
        # The owner's own Secret: no Secret of the chart's, the same files from theirs.
        mine = render("signIn.providers[0].key=corp-ad", "signIn.providers[0].kind=ldap",
                      "signIn.providers[0].secrets[0]=bind_password", "signIn.existingSecret=our-sign-in")
        self.assertNotIn("kind: Secret", mine)
        self.assertIn("secretName: our-sign-in", mine)
        # Refused at install: a secret among the plain fields (it would sit in the pod's spec), a provider's secrets
        # with nothing to read them from, one the chart's Secret lacks, a provider without its key.
        for values, said in ((("signIn.providers[0].key=corp-ad", "signIn.providers[0].bind_password=x"),
                              "corp-ad's bind_password is a secret"),
                             (("signIn.providers[0].key=corp-ad", "signIn.providers[0].secrets[0]=bind_password"),
                              "corp-ad names its bind_password: give signIn.existingSecret or signIn.secrets"),
                             (("signIn.providers[0].key=corp-ad", "signIn.providers[0].secrets[0]=bind_password",
                               "signIn.secrets.other=x"), "signIn.secrets has no corp-ad.bind_password"),
                             (("signIn.providers[0].kind=ldap",), "each provider has a key")):
            with self.assertRaisesRegex(AssertionError, re.escape(said)):
                render(*values)
        # Nothing of it without the values.
        self.assertNotIn("OPENDMT3_SIGNIN", render())
        self.assertNotIn("sign-in", render())

    def test_a_checkout_with_windows_line_endings_renders_the_same_names(self):
        # SIGN-72: git on Windows checks text files out with CR LF line endings (core.autocrlf, as Git for Windows and
        # GitHub's Windows runner have it). The chart rendered from such a copy names the providers' secret files as
        # from the repository's own: a CR left in a name is a key the Secret does not have, and the pod never starts.
        made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, made)
        chart = os.path.join(made, "opendmt3")
        shutil.copytree(CHART, chart)
        for here, _, names in os.walk(chart):
            for name in names:
                path = os.path.join(here, name)
                with open(path, "rb") as f:
                    raw = f.read()
                with open(path, "wb") as f:
                    # Every line ended CR LF, whichever endings this checkout has (a Windows one has CR LF already).
                    f.write(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        values = os.path.join(made, "values.yaml")
        with open(values, "w", encoding="utf-8") as f:
            f.write(SIGN_IN_VALUES)
        text = helm("template", "dmt3", chart, "-f", values)
        deployment = next(d for d in text.split("\n---") if "kind: Deployment" in d)
        # Both names whole in the Secret's items, the first as the last.
        self.assertIn('- key: "corp-ad.bind_password"\n                path: "corp-ad.bind_password"', deployment)
        self.assertIn('- key: "campus.client_secret"\n                path: "campus.client_secret"', deployment)
        # A CR inside a quoted value is written \r: none anywhere in what the chart makes.
        self.assertNotIn("\\r", text)

    def test_a_cache_of_the_owners_or_the_charts_own_valkey(self):
        # CACHE-11: no cache by default; a cache of the owner's (its address, its password a file from their Secret)
        # or the chart's own Valkey (a Secret with its password, the chart's or the owner's, one pod, its Service), told
        # to every service's server alone, never the first account's init container; refused at install when both are
        # asked for, or a Secret names no cache.
        plain = render()
        self.assertNotIn("OPENDMT3_CACHE", plain)
        self.assertNotIn("valkey", plain)
        split = ["layout=split", "database.url=postgresql://odt3@db.example:5432/odt3", "admin.enabled=true",
                 "admin.password=abc12345"]
        out = render(*split, "cache.url=rediss://opendmt3@cache.example:6380/2", "cache.existingSecret=our-cache")
        deployments = [d for d in out.split("\n---") if "\nkind: Deployment" in d]
        self.assertEqual(len(deployments), 3)
        for d in deployments:
            server = d.split("\n      containers:", 1)[1]
            self.assertRegex(server, r"- name: OPENDMT3_CACHE\n\s+value: \"rediss://opendmt3@cache.example:6380/2\"\n")
            self.assertRegex(server, r"- name: OPENDMT3_CACHE_PASSWORD_FILE\n\s+value: /etc/opendmt3/cache/password\n")
            self.assertIn("mountPath: /etc/opendmt3/cache\n              readOnly: true", server)
            self.assertRegex(server, r"- name: cache-password\n\s+secret:\n\s+secretName: our-cache\n")
            if "initContainers:" in d:
                self.assertNotIn("OPENDMT3_CACHE", d.split("initContainers:", 1)[1].split("\n      containers:")[0])
        self.assertNotIn("valkey", out)
        # The chart's own Valkey, beside a split.
        helm("lint", "--strict", CHART, "--set", "cache.valkey.enabled=true")
        out = render(*split, "cache.valkey.enabled=true")
        docs = out.split("\n---")
        [secret] = [d for d in docs if "\nkind: Secret" in d and "\n  name: dmt3-opendmt3-cache\n" in d]
        password = re.search(r'\n  password: "(\w+)"', secret).group(1)
        self.assertEqual(len(password), 32)
        [valkey] = [d for d in docs if "\nkind: Deployment" in d and "\n  name: dmt3-opendmt3-cache\n" in d]
        self.assertIn("image: valkey/valkey:8.1.12", valkey)
        # Its password from that Secret's file, put where Valkey reads it; nothing saved on a disk, its own limit.
        self.assertIn(" > /run/valkey/valkey.conf &&", valkey)
        self.assertRegex(valkey, r'- --save\n\s+- ""\n\s+- --appendonly\n\s+- "no"\n\s+- --maxmemory\n\s+- "64mb"\n')
        self.assertRegex(valkey, r"- name: password\n\s+secret:\n\s+secretName: dmt3-opendmt3-cache\n")
        # The password only in the Secret: never in the pod's command, its environment or its annotations.
        self.assertNotIn(password, valkey)
        self.assertIn("runAsUser: 999", valkey)
        self.assertIn("readOnlyRootFilesystem: true", valkey)
        # Its pods carry Valkey's name, so no Service of the server's selects them (theirs is opendmt3's).
        self.assertIn("      labels:\n        app.kubernetes.io/name: valkey\n", valkey)
        [service] = [d for d in docs if "\nkind: Service" in d and "\n  name: dmt3-opendmt3-cache\n" in d]
        self.assertIn("  selector:\n    app.kubernetes.io/name: valkey\n", service)
        for d in docs:
            if "\nkind: Service" in d and "\n  name: dmt3-opendmt3-cache\n" not in d:
                self.assertIn("app.kubernetes.io/name: opendmt3", d.split("selector:", 1)[1])
        servers = [d for d in docs if "\nkind: Deployment" in d and "OPENDMT3_ROLE" in d]
        self.assertEqual(len(servers), 3)
        for d in servers:
            self.assertRegex(d, r"- name: OPENDMT3_CACHE\n\s+value: \"redis://dmt3-opendmt3-cache:6379/0\"\n")
            self.assertRegex(d, r"- name: cache-password\n\s+secret:\n\s+secretName: dmt3-opendmt3-cache\n")
        # The one pod takes it the same way.
        self.assertRegex(render("cache.valkey.enabled=true"),
                         r"- name: OPENDMT3_CACHE\n\s+value: \"redis://dmt3-opendmt3-cache:6379/0\"\n")
        # The owner's Secret for the chart's Valkey: read by it and by every server, none made, the same at each
        # rendering (a tool that does not ask the cluster would make a new password every time).
        ours = split + ["cache.valkey.enabled=true", "cache.existingSecret=our-cache"]
        out = render(*ours)
        self.assertEqual(out, render(*ours))
        self.assertEqual(len(re.findall(r"secretName: our-cache\n", out)), 4)
        self.assertNotIn("secretName: dmt3-opendmt3-cache", out)
        self.assertFalse([d for d in out.split("\n---") if "\nkind: Secret" in d and "-cache\n" in d])
        for values, said in ((("cache.url=redis://cache.example:6379/0", "cache.valkey.enabled=true"),
                              "cache.url names a cache of yours and cache.valkey.enabled makes the chart's own"),
                             (("cache.existingSecret=our-cache",),
                              "cache.existingSecret holds a cache's password: name that cache in cache.url")):
            with self.assertRaisesRegex(AssertionError, re.escape(said)):
                render(*values)


    @unittest.skipIf(sys.platform == "win32", "the pod's own shell")
    def test_the_valkeys_password_and_limit_are_taken_as_the_owner_wrote_them(self):
        # CACHE-30: a Secret made from a file saved on Windows or with a line's end: the server leaves that end out, and
        # so does the Valkey (before, a carriage return became part of its password and no service signed in). A limit
        # in bytes as a values file has it, a number, is not turned into 1.34e+08, which Valkey refuses.
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        values = os.path.join(folder, "values.yaml")
        for said, limit in (("134217728", "134217728"), ('"96mb"', "96mb"), ("64mb", "64mb")):
            with open(values, "w", encoding="utf-8") as f:
                f.write("cache:\n  existingSecret: ours\n  valkey:\n    enabled: true\n    maxmemory: %s\n" % said)
            out = helm("template", "dmt3", CHART, "-f", values)
            self.assertRegex(out, r'- --maxmemory\n\s+- "%s"\n' % limit)
        line = re.search(r"\n\s+(printf 'requirepass .*) &&\n", out).group(1)
        for end in ("", "\n", "\r\n"):
            for password in ("plain", 'a\\b"c$d%s e'):
                with open(os.path.join(folder, "password"), "w", encoding="utf-8", newline="") as f:
                    f.write(password + end)
                subprocess.run(["sh", "-c", line.replace("/etc/valkey", folder).replace("/run/valkey", folder)],
                               check=True, timeout=30)
                with open(os.path.join(folder, "valkey.conf"), encoding="utf-8", newline="") as f:
                    self.assertEqual(f.read(), 'requirepass "%s"\n' % password.replace("\\", "\\\\").replace('"', '\\"'))


@unittest.skipIf(sys.platform == "win32", "deploy/kind/up.sh runs on Linux and macOS")
class KindRunnerTest(unittest.TestCase):
    """deploy/kind/up.sh's names: the cluster's and the image's both the run's own (OPENDMT3_E2E_NAME), so two runs at
    once on one PC never build over each other's image or load the other's onto their node; the chart is installed
    with that image's tag."""

    def names(self, run_name=None):
        """The cluster and the image up.sh would use, as bash reads its own lines with OPENDMT3_E2E_NAME so."""
        with open(KIND_UP, encoding="utf-8") as f:
            lines = [line for line in f.read().split("\n") if re.match(r"^(CLUSTER|CTX|NS|IMAGE)=", line)]
        env = {k: v for k, v in os.environ.items() if k != "OPENDMT3_E2E_NAME"}
        if run_name:
            env["OPENDMT3_E2E_NAME"] = run_name
        done = subprocess.run(["bash", "-c", "\n".join(lines) + '\necho "$CLUSTER $IMAGE"'], capture_output=True,
                              text=True, env=env, timeout=30)
        return done.stdout.split()

    def test_a_runs_image_is_its_own_and_the_chart_is_given_its_tag(self):
        # REPO-106
        # Without a name, the names the guide gives; with one, the image's tag is the run's as its cluster is.
        self.assertEqual(self.names(), ["odt3-srv-kind", "opendmt3-server:kind"])
        self.assertEqual(self.names("odt3-paths"), ["odt3-paths-kind", "opendmt3-server:odt3-paths-kind"])
        # The chart is told the tag (its values say kind).
        with open(KIND_UP, encoding="utf-8") as f:
            script = f.read()
        install = script[script.index("upgrade --install"):]
        self.assertIn('--set image.tag="${IMAGE#*:}"', install[:install.index("--wait")])


if __name__ == "__main__":
    unittest.main()
