from fit.domain.fit import Garment
from fit.service.people import QualityPage
from fit.service.ports import Actor, Conflict, Missing


class PgProfiles:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop
        self.scope = (actor.shop, actor.owner)

    def status(self, lock=False):
        return self.db.execute(
            """SELECT consent_at,history,training,deleted_at FROM profile
            WHERE shop=%s AND owner_id=%s"""
            + (" FOR UPDATE" if lock else ""),
            self.scope,
        ).fetchone()

    def consent(self, history: bool, training: bool):
        row = self.db.execute(
            """INSERT INTO profile(shop,owner_id,history,training) VALUES(%s,%s,%s,%s)
           ON CONFLICT(shop,owner_id) DO UPDATE SET history=excluded.history,training=excluded.training,
           consent_at=CASE WHEN profile.training=excluded.training THEN profile.consent_at ELSE now() END
           WHERE profile.deleted_at IS NULL""",
            (*self.scope, history, training),
        )
        if not row.rowcount:
            raise Conflict("deleted")
        if not history:
            self.db.execute("DELETE FROM history_link WHERE shop=%s AND owner_id=%s", self.scope)
        if not training:
            self.db.execute("DELETE FROM training_input WHERE shop=%s AND owner_id=%s", self.scope)

    def items(self):
        return self.db.execute(
            """SELECT id,label,waist_mm,inseam_mm,hip_mm,rise_mm,cut,stretch,revision
            FROM reference_item JOIN profile USING(shop,owner_id)
            WHERE shop=%s AND owner_id=%s AND deleted_at IS NULL ORDER BY label,id""",
            self.scope,
        ).fetchall()

    def save(self, identity: str, label: str, item: Garment, revision: int):
        values = (
            label,
            item.waist.mm,
            item.inseam.mm,
            item.hip.mm if item.hip else None,
            item.rise.mm if item.rise else None,
            item.cut,
            item.stretch,
        )
        if revision:
            updated = self.db.execute(
                """UPDATE reference_item SET label=%s,waist_mm=%s,inseam_mm=%s,hip_mm=%s,
                rise_mm=%s,cut=%s,stretch=%s,revision=revision+1 WHERE shop=%s AND owner_id=%s AND id=%s AND revision=%s""",
                (*values, *self.scope, identity, revision),
            )
            if not updated.rowcount:
                raise Conflict("revision")
        else:
            self.db.execute(
                """INSERT INTO reference_item(shop,owner_id,id,label,waist_mm,inseam_mm,hip_mm,rise_mm,cut,stretch)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (*self.scope, identity, *values),
            )

    def forget(self):
        changed = self.db.execute(
            """UPDATE profile SET deleted_at=now(),history=false,training=false
            WHERE shop=%s AND owner_id=%s AND deleted_at IS NULL""",
            self.scope,
        )
        if changed.rowcount:
            self.db.execute(
                """INSERT INTO job(shop,kind,dedup,object_key) VALUES(%s,'purge',%s,'')
                ON CONFLICT DO NOTHING""",
                self.scope,
            )
        self.db.execute(
            "DELETE FROM access_session WHERE shop=%s AND owner_id=%s AND role='shopper'",
            self.scope,
        )

    def purge(self):
        task = self.db.execute(
            """SELECT id,dedup FROM job WHERE shop=%s AND kind='purge' AND state='pending'
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (self.shop,),
        ).fetchone()
        if not task:
            return 0
        scope = (self.shop, task["dedup"])
        self.db.execute("DELETE FROM history_link WHERE shop=%s AND owner_id=%s", scope)
        self.db.execute("DELETE FROM reference_item WHERE shop=%s AND owner_id=%s", scope)
        self.db.execute("DELETE FROM training_input WHERE shop=%s AND owner_id=%s", scope)
        self.db.execute(
            "UPDATE job SET state='done',object_key='' WHERE shop=%s AND id=%s",
            (self.shop, task["id"]),
        )
        return 1

    def inputs(self):
        return self.db.execute(
            """SELECT t.owner_id,t.decision_id,t.sku,t.features,t.captured_at,
            p.consent_at,p.training,p.deleted_at FROM training_input t JOIN profile p USING(shop,owner_id)
            WHERE t.shop=%s AND p.deleted_at IS NULL AND p.training""",
            (self.shop,),
        ).fetchall()


class PgOperations:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop
        self.actor = actor

    def audit(self, action: str, target: str):
        self.db.execute(
            "INSERT INTO audit(shop,operator,action,target) VALUES(%s,%s,%s,%s)",
            (self.shop, self.actor.owner, action, target),
        )

    def diagnostic(self, decision_id: str):
        row = self.db.execute(
            """SELECT decision_id,catalog_version,policy_version,model_version,status,method,reason,fallback,created_at
            FROM decision d WHERE shop=%s AND decision_id=%s AND NOT expired
            AND d.created_at>now()-(SELECT retention_days FROM shop s WHERE s.shop=d.shop)*interval '1 day'""",
            (self.shop, decision_id),
        ).fetchone()
        if not row:
            raise Missing("decision")
        self.audit("diagnostic", decision_id)
        return row

    def settings(self):
        args = (self.shop,)
        settings = self.db.execute(
            "SELECT enabled,integration_enabled,retention_days,revision FROM shop WHERE shop=%s",
            args,
        ).fetchone()
        settings["domains"] = [
            r["origin"]
            for r in self.db.execute(
                "SELECT origin FROM storefront WHERE shop=%s ORDER BY origin", args
            )
        ]
        settings["staff"] = self.db.execute(
            "SELECT owner_id,role FROM staff WHERE shop=%s ORDER BY owner_id", args
        ).fetchall()
        settings["audit"] = self.db.execute(
            "SELECT occurred_at,operator,action,target FROM audit WHERE shop=%s ORDER BY id DESC LIMIT 50",
            args,
        ).fetchall()
        return settings

    def configure(self, revision, enabled, integration, days):
        result = self.db.execute(
            """UPDATE shop SET revision=revision+1,enabled=%s,integration_enabled=%s,retention_days=%s
            WHERE shop=%s AND revision=%s""",
            (enabled, integration, days, self.shop, revision),
        )
        if not result.rowcount:
            raise Conflict("revision")
        self.audit("settings", f"enabled={enabled},integration={integration},days={days}")

    def role(self, owner, role):
        if role:
            self.db.execute(
                """INSERT INTO staff(shop,owner_id,role) VALUES(%s,%s,%s)
                ON CONFLICT(shop,owner_id) DO UPDATE SET role=excluded.role""",
                (self.shop, owner, role),
            )
            self.db.execute(
                "DELETE FROM office_account WHERE shop=%s AND owner_id=%s AND invitation_hash IS NOT NULL",
                (self.shop, owner),
            )
        else:
            self.db.execute("DELETE FROM staff WHERE shop=%s AND owner_id=%s", (self.shop, owner))
        self.db.execute(
            "DELETE FROM access_session WHERE shop=%s AND owner_id=%s AND role!='shopper'",
            (self.shop, owner),
        )
        self.audit("role", owner + "=" + str(role))

    def domain(self, origin, active):
        if active:
            self.db.execute(
                "INSERT INTO storefront VALUES(%s,%s) ON CONFLICT DO NOTHING", (self.shop, origin)
            )
        else:
            if self.db.execute(
                "SELECT 1 FROM access_session WHERE shop=%s AND session_id=%s AND origin=%s",
                (self.shop, self.actor.session, origin),
            ).fetchone():
                raise Conflict("active_origin")
            self.db.execute(
                "DELETE FROM storefront WHERE shop=%s AND origin=%s", (self.shop, origin)
            )
        self.audit("domain", origin + "=" + str(active))

    def queue(self, page: QualityPage):
        args = (self.shop, page.batch, page.batch)
        tasks, items, imports = 20, 25, 10
        issues = self.db.execute(
            """SELECT id,batch,row_number,problem,resolved_at,checked_version
            FROM issue WHERE shop=%s AND (%s::text IS NULL OR batch=%s)
            ORDER BY resolved_at DESC NULLS FIRST,id DESC LIMIT %s OFFSET %s""",
            (*args, tasks + 1, tasks * (page.issue_page - 1)),
        ).fetchall()
        measurements = self.db.execute(
            """WITH page AS (
            SELECT v.shop,v.version,v.sku,v.style_id,v.size,v.batch,c.created_at FROM variant v
            JOIN catalog c USING(shop,version)
            WHERE v.shop=%s AND (%s::text IS NULL OR v.batch=%s) AND (%s::text IS NULL OR v.sku=%s)
            ORDER BY c.created_at DESC,v.version,v.sku LIMIT %s OFFSET %s)
            SELECT v.version,sku,style_id,size,batch,zone,mm,tolerance,method,source,
            s.active_version=v.version AS active,q.since AS blocked
            FROM page v JOIN measurement m USING(shop,version,sku)
            JOIN shop s USING(shop) LEFT JOIN quarantine q USING(shop,batch)
            ORDER BY v.created_at DESC,v.version,sku,zone""",
            (*args, page.sku, page.sku, items + 1, items * (page.item_page - 1)),
        )
        groups = {}
        for row in measurements:
            groups.setdefault((row["version"], row["sku"]), []).append(row)
        jobs = self.db.execute(
            """SELECT id,state,result,attempts FROM job WHERE shop=%s AND kind='import'
            ORDER BY id DESC LIMIT %s OFFSET %s""",
            (self.shop, imports + 1, imports * (page.job_page - 1)),
        ).fetchall()
        return {
            "issues": issues[:tasks],
            "more_issues": len(issues) > tasks,
            "measurements": [r for group in list(groups.values())[:items] for r in group],
            "more_items": len(groups) > items,
            "jobs": jobs[:imports],
            "more_jobs": len(jobs) > imports,
        }

    def task(self, batch, problem):
        row = self.db.execute(
            """INSERT INTO issue(shop,batch,problem) SELECT shop,batch,%s FROM variant
            WHERE shop=%s AND batch=%s LIMIT 1 RETURNING id""",
            (problem, self.shop, batch),
        ).fetchone()
        if not row:
            raise Missing("batch")
        self.audit("task", str(row["id"]))
        return row["id"]

    def inspect(self, identity, version):
        changed = self.db.execute(
            """UPDATE issue i SET resolved_at=now(),checked_version=%s FROM shop s
            WHERE i.id=%s AND i.shop=%s AND i.resolved_at IS NULL AND s.shop=i.shop AND s.active_version=%s
            AND (coalesce(i.batch,'')='' OR EXISTS (SELECT 1 FROM variant v WHERE v.shop=s.shop AND
                v.version=s.active_version AND v.batch=i.batch))""",
            (version, identity, self.shop, version),
        )
        if not changed.rowcount:
            raise Conflict("review_version")
        self.audit("verified", str(identity) + "@" + version)

    def isolate(self, batch, active):
        if active:
            row = self.db.execute(
                """INSERT INTO quarantine(shop,batch) SELECT shop,batch FROM variant WHERE shop=%s AND batch=%s
                LIMIT 1 ON CONFLICT DO NOTHING""",
                (self.shop, batch),
            )
            if not row.rowcount:
                raise Conflict("batch")
        else:
            self.db.execute("DELETE FROM quarantine WHERE shop=%s AND batch=%s", (self.shop, batch))
        self.audit("isolation", batch + "=" + str(active))
