"""
SQL query text for every report. Copied verbatim from the pre-refactor
app.py - none of the SQL logic was touched, only where/when it gets
executed (see cache_manager.py, reports.py, scheduler.py, app.py).
"""

DISPOSITION_QUERY = """
DECLARE @Campaign_Name NVARCHAR(255) = ?;
DECLARE @Call_Date DATE = ?;

WITH BaseCalls AS (
    SELECT
        Disposition_Name,
        RIGHT(Client_Number, 10) AS mobile,
        CAST([Date] AS DATE) AS Call_Date
    FROM [RUNO].[dbo].[Dialer_CDR_NonDND]
    WHERE Disposition_Name IS NOT NULL
      AND Campaign_Name = @Campaign_Name
      AND CAST([Date] AS DATE) = @Call_Date
),
UniqueAttempts AS (
    SELECT DISTINCT
        Disposition_Name,
        mobile,
        Call_Date
    FROM BaseCalls
),
AttemptsPerDisposition AS (
    SELECT
        Disposition_Name,
        mobile,
        COUNT(*) AS Attempt_Count
    FROM BaseCalls
    GROUP BY Disposition_Name, mobile
),
DispositionSummary AS (
    SELECT
        ua.Disposition_Name,
        COUNT(DISTINCT ua.mobile) AS Unique_Clients,
        COUNT(*) AS Total_Attempts,
        ROUND(AVG(CAST(apd.Attempt_Count AS FLOAT)), 2) AS Avg_Attempts
    FROM UniqueAttempts ua
    JOIN AttemptsPerDisposition apd
        ON ua.Disposition_Name = apd.Disposition_Name AND ua.mobile = apd.mobile
    GROUP BY ua.Disposition_Name
),
TotalCalls AS (
    SELECT COUNT(*) AS Total_Unique_Calls FROM UniqueAttempts
),
FinalResult AS (
    SELECT
        ds.Disposition_Name,
        ds.Unique_Clients AS Unique_Calls,
        CONCAT(ROUND(ds.Unique_Clients * 100.0 / NULLIF(tc.Total_Unique_Calls, 0), 2), '%') AS Percentage_Of_Calls,
        ds.Avg_Attempts
    FROM DispositionSummary ds
    CROSS JOIN TotalCalls tc
)
SELECT Disposition_Name AS Disposition, Unique_Calls, Percentage_Of_Calls AS Percentage, Avg_Attempts
FROM (
    SELECT * FROM FinalResult
    UNION ALL
    SELECT
        'TOTAL',
        SUM(Unique_Calls),
        CONCAT(
            FORMAT(ROUND(SUM(CAST(REPLACE(Percentage_Of_Calls, '%', '') AS FLOAT)), 2), '0.00'),
            '%'
        ),
        ROUND(AVG(Avg_Attempts), 2)
    FROM FinalResult
) dd
ORDER BY
    CASE WHEN Disposition_Name = 'TOTAL' THEN 1 ELSE 0 END,
    Unique_Calls DESC;
"""

CAMPAIGNS_QUERY = """
SELECT DISTINCT Campaign_Name
FROM [RUNO].[dbo].[Dialer_CDR_NonDND]
WHERE Campaign_Name IS NOT NULL
ORDER BY Campaign_Name;
"""


def _waterfall_query(pre_api_push_flag, final_temp_table):
    return f"""
SET NOCOUNT ON;

DROP TABLE IF EXISTS #TEMP0, #temp1, #temp2, #temp3, #temp4, #temp5, #temp6, #temp7, #base, #final_waterfall, {final_temp_table};

DECLARE @start_date DATE = CAST(DATEADD(DAY, -30, GETDATE()) AS DATE);

SELECT
    CAST(LATEST_SIGNUP_AT AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS L_signed
INTO #temp0
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND LATEST_SIGNUP_AT IS NOT NULL
  AND CAST(LATEST_SIGNUP_AT AS DATE) >= @start_date
GROUP BY CAST(LATEST_SIGNUP_AT AS DATE);

SELECT
    CAST(signed_up AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS signed
INTO #temp1
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND signed_up IS NOT NULL
  AND CAST(signed_up AS DATE) >= @start_date
GROUP BY CAST(signed_up AS DATE);

SELECT
    CAST(unlocked_date AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS unlocks
INTO #temp2
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND signed_up IS NOT NULL
  AND unlocked_date IS NOT NULL
  AND CAST(unlocked_date AS DATE) >= @start_date
GROUP BY CAST(unlocked_date AS DATE);

SELECT
    CAST(applied_date AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS applies
INTO #temp3
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND signed_up IS NOT NULL
  AND applied_date IS NOT NULL
  AND CAST(applied_date AS DATE) >= @start_date
GROUP BY CAST(applied_date AS DATE);

SELECT
    CAST(kyc_completed_date AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS kycs_done
INTO #temp4
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND signed_up IS NOT NULL
  AND kyc_completed_date IS NOT NULL
  AND CAST(kyc_completed_date AS DATE) >= @start_date
GROUP BY CAST(kyc_completed_date AS DATE);

SELECT
    CAST(approved_date AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS approves
INTO #temp5
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND signed_up IS NOT NULL
  AND approved_date IS NOT NULL
  AND CAST(approved_date AS DATE) >= @start_date
GROUP BY CAST(approved_date AS DATE);

SELECT
    CAST(agreement_signed_date AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS agreement_signed
INTO #temp6
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND signed_up IS NOT NULL
  AND agreement_signed_date IS NOT NULL
  AND CAST(agreement_signed_date AS DATE) >= @start_date
GROUP BY CAST(agreement_signed_date AS DATE);

SELECT
    CAST(loan_disbursed_date AS DATE) AS [date],
    COUNT(DISTINCT lead_id) AS loan_disburseds,
    SUM(TRY_CAST(loan_amount AS FLOAT)) AS loan_disb_amt
INTO #temp7
FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
WHERE hit_time >= CAST(GETDATE() AS DATE)
  AND pre_api_push_flag = '{pre_api_push_flag}'
  AND signed_up IS NOT NULL
  AND loan_disbursed_date IS NOT NULL
  AND CAST(loan_disbursed_date AS DATE) >= @start_date
GROUP BY CAST(loan_disbursed_date AS DATE);

SELECT
    COALESCE(M.[date], a.[date], b.[date], c.[date], d.[date], e.[date], f.[date], g.[date]) AS [date],
    ISNULL(M.L_signed, 0) AS L_signed,
    ISNULL(a.signed, 0) AS signed,
    ISNULL(b.unlocks, 0) AS unlocks,
    ISNULL(c.applies, 0) AS applies,
    ISNULL(d.kycs_done, 0) AS kycs_done,
    ISNULL(e.approves, 0) AS approves,
    ISNULL(f.agreement_signed, 0) AS agreement_signed,
    ISNULL(g.loan_disburseds, 0) AS loan_disburseds,
    ISNULL(g.loan_disb_amt, 0) AS loan_disb_amt
INTO #base
FROM #TEMP0 M
FULL OUTER JOIN #temp1 a ON M.[date] = a.[date]
FULL OUTER JOIN #temp2 b ON COALESCE(M.[date], a.[date]) = b.[date]
FULL OUTER JOIN #temp3 c ON COALESCE(M.[date], a.[date], b.[date]) = c.[date]
FULL OUTER JOIN #temp4 d ON COALESCE(M.[date], a.[date], b.[date], c.[date]) = d.[date]
FULL OUTER JOIN #temp5 e ON COALESCE(M.[date], a.[date], b.[date], c.[date], d.[date]) = e.[date]
FULL OUTER JOIN #temp6 f ON COALESCE(M.[date], a.[date], b.[date], c.[date], d.[date], e.[date]) = f.[date]
FULL OUTER JOIN #temp7 g ON COALESCE(M.[date], a.[date], b.[date], c.[date], d.[date], e.[date], f.[date]) = g.[date]
WHERE COALESCE(M.[date], a.[date], b.[date], c.[date], d.[date], e.[date], f.[date], g.[date]) >= @start_date;

SELECT
    CAST([date] AS VARCHAR(20)) AS [date],
    signed,
    unlocks,
    applies,
    approves,
    agreement_signed,
    loan_disburseds,
    CAST(unlocks * 100.0 / NULLIF(signed, 0) AS DECIMAL(10,2)) AS unlocks_per_signed_pct,
    CAST(applies * 100.0 / NULLIF(unlocks, 0) AS DECIMAL(10,2)) AS applies_per_unlocks_pct,
    CAST(approves * 100.0 / NULLIF(applies, 0) AS DECIMAL(10,2)) AS approves_per_kyc_pct,
    CAST(agreement_signed * 100.0 / NULLIF(approves, 0) AS DECIMAL(10,2)) AS agreement_per_approves_pct,
    CAST(loan_disburseds * 100.0 / NULLIF(agreement_signed, 0) AS DECIMAL(10,2)) AS disbursed_per_agreement_pct
INTO #final_waterfall
FROM #base
WHERE [date] >= '2026-06-01'

UNION ALL

SELECT
    'TOTAL' AS [date],
    SUM(signed),
    SUM(unlocks),
    SUM(applies),
    SUM(approves),
    SUM(agreement_signed),
    SUM(loan_disburseds),
    CAST(SUM(unlocks) * 100.0 / NULLIF(SUM(signed), 0) AS DECIMAL(10,2)),
    CAST(SUM(applies) * 100.0 / NULLIF(SUM(unlocks), 0) AS DECIMAL(10,2)),
    CAST(SUM(approves) * 100.0 / NULLIF(SUM(applies), 0) AS DECIMAL(10,2)),
    CAST(SUM(agreement_signed) * 100.0 / NULLIF(SUM(approves), 0) AS DECIMAL(10,2)),
    CAST(SUM(loan_disburseds) * 100.0 / NULLIF(SUM(agreement_signed), 0) AS DECIMAL(10,2))
FROM #base
WHERE [date] >= '2026-06-01';

SELECT * INTO {final_temp_table}
FROM #final_waterfall
WHERE [date] >= '2026-06-01'
ORDER BY
    CASE WHEN [date] = 'TOTAL' THEN 1 ELSE 0 END,
    TRY_CAST([date] AS DATE);

SELECT * FROM {final_temp_table}
ORDER BY
    CASE WHEN [date] = 'TOTAL' THEN 1 ELSE 0 END,
    TRY_CAST([date] AS DATE);
"""


WATERFALL_QUERIES = {
    "new": {
        "title": "New Leads Waterfall",
        "subtitle": "pre_api_push_flag = 'non-existing' \u00b7 last 30 days",
        "sql": _waterfall_query("non-existing", "#new"),
    },
    "existing": {
        "title": "Existing Leads Waterfall",
        "subtitle": "pre_api_push_flag = 'Existing' \u00b7 last 30 days",
        "sql": _waterfall_query("Existing", "#newS"),
    },
}


def _unlock_nonexisting_query():
    return """
SET NOCOUNT ON;

DROP TABLE IF EXISTS #workable_1, #mis, #olyv, #workable, #wa, #UnlockDelayBucketReport, #mainpp;

WITH CombinedRanked AS (
    SELECT
        lead_id,
        lead_created_at AS lead_created_at,
        rejection_reason,
        unlocked_date AS unlocked_date,
        unlock_amount,
        applied_date AS applied_date,
        kyc_completed_date AS kyc_completed_date,
        loan_disbursed_date AS loan_disbursed_date,
        approved_date AS approved_date,
        agreement_signed_date AS agreement_signed_date,
        loan_amount,
        pre_api_push_flag,
        'MIS' AS source,
        ROW_NUMBER() OVER (
            PARTITION BY lead_id
            ORDER BY unlocked_date DESC
        ) AS rn
    FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
    WHERE
        hit_time >= CAST(getdate() AS DATE)
        AND [pre_api_push_flag] = 'Non-Existing'
        AND unlocked_date >= '2026-07-01'
)
SELECT *
INTO #workable_1
FROM CombinedRanked
WHERE rn = 1;

;WITH raw_data AS (
    SELECT
        lead_id,
        lead_created_at AS lead_created_at,
        unlocked_date AS unlocked_date,
        applied_date AS applied_date,
        kyc_completed_date AS kyc_completed_date,
        approved_date AS approved_date,
        agreement_signed_date AS agreement_signed_date,
        loan_disbursed_date AS loan_disbursed_date,
        unlock_amount,
        loan_amount,
        rejection_reason,
        pre_api_push_flag,
        1 AS Journey_START,
        CASE WHEN unlocked_date IS NOT NULL THEN 1 ELSE 0 END AS unlocked_flag,
        CASE WHEN applied_date IS NOT NULL THEN 1 ELSE 0 END AS applied_flag,
        CASE WHEN kyc_completed_date IS NOT NULL THEN 1 ELSE 0 END AS kyc_completed_flag,
        CASE WHEN approved_date IS NOT NULL THEN 1 ELSE 0 END AS approved_flag,
        CASE WHEN agreement_signed_date IS NOT NULL THEN 1 ELSE 0 END AS sign_agreement_flag,
        CASE WHEN loan_disbursed_date IS NOT NULL THEN 1 ELSE 0 END AS disbursed_flag,
        CASE
            WHEN loan_disbursed_date IS NOT NULL AND rn = 1
            THEN TRY_CAST(loan_amount AS FLOAT)
            ELSE NULL
        END AS disbursed_amount,
        CASE
            WHEN loan_disbursed_date IS NOT NULL THEN 'Disbursed'
            WHEN agreement_signed_date IS NOT NULL THEN 'Sign Agreement'
            WHEN approved_date IS NOT NULL THEN 'Approved'
            WHEN kyc_completed_date IS NOT NULL THEN 'KYC Completed'
            WHEN applied_date IS NOT NULL THEN 'Applied'
            WHEN unlocked_date IS NOT NULL THEN 'Unlocked'
            ELSE 'Journey Start'
        END AS stage
    FROM #workable_1
    WHERE rn = 1
)
SELECT *
INTO #wa
FROM raw_data
WHERE unlocked_date IS NOT NULL;

SELECT
    TRY_CAST(unlocked_date AS DATE) AS Unlock_day,
    COUNT(DISTINCT CASE WHEN unlocked_date >= unlocked_date THEN lead_id END) AS unlocked
INTO #UnlockDelayBucketReport
FROM #wa
GROUP BY TRY_CAST(unlocked_date AS DATE);

SELECT *
INTO #mainpp
FROM
(
    SELECT
        CONVERT(VARCHAR(10), Unlock_day, 120) AS Unlock_day,
        unlocked
    FROM #UnlockDelayBucketReport
    WHERE Unlock_day >= '2026-07-01'

    UNION ALL

    SELECT
        'TOTAL' AS Unlock_day,
        SUM(unlocked) AS unlocked
    FROM #UnlockDelayBucketReport
    WHERE Unlock_day >= '2026-07-01'
) A;

SELECT * FROM #mainpp
ORDER BY
    CASE WHEN Unlock_day = 'TOTAL' THEN 1 ELSE 0 END,
    TRY_CAST(Unlock_day AS DATE);
"""


def _unlock_existing_query():
    return """
SET NOCOUNT ON;

DROP TABLE IF EXISTS #workable, #mis, #olyv, #workable_1, #UnlockDelayBucketReport, #mainapp;

WITH CombinedRanked AS (
    SELECT *
    FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
    WHERE
        hit_time >= CAST(getdate() AS DATE)
        AND lead_created_at >= CAST(GETDATE() - 30 AS DATE)
        AND [pre_api_push_flag] = 'Existing'
)
SELECT *
INTO #workable_1
FROM CombinedRanked;

SELECT
    TRY_CAST(w.unlocked_date AS DATE) AS Unlock_day,
    COUNT(DISTINCT CASE
        WHEN TRY_CAST(w.unlocked_date AS DATE) IS NOT NULL
         AND w.unlocked_date >= w.lead_created_at
        THEN w.lead_id
    END) AS unlocked
INTO #UnlockDelayBucketReport
FROM #workable_1 w
CROSS APPLY
(
    SELECT MAX(dt) AS Max_Stage_Date
    FROM (VALUES
            (w.signed_up),
            (w.unlocked_date)
         ) v(dt)
) x
WHERE unlocked_date >= '2026-07-01'
GROUP BY TRY_CAST(w.unlocked_date AS DATE);

SELECT * INTO #mainapp
FROM
(
    SELECT
        CAST(Unlock_day AS VARCHAR(10)) AS Unlock_day,
        unlocked
    FROM #UnlockDelayBucketReport

    UNION ALL

    SELECT
        'TOTAL' AS Unlock_day,
        SUM(unlocked)
    FROM #UnlockDelayBucketReport
) A
WHERE Unlock_day >= '2026-07-01';

SELECT * FROM #mainapp
ORDER BY
    CASE WHEN Unlock_day = 'TOTAL' THEN 1 ELSE 0 END,
    TRY_CAST(Unlock_day AS DATE);
"""


UNLOCK_QUERIES = {
    "nonexisting": {
        "title": "Unlock Delay Report - New Leads",
        "subtitle": "pre_api_push_flag = 'Non-Existing' \u00b7 from 2026-07-01",
        "sql": _unlock_nonexisting_query(),
    },
    "existing": {
        "title": "Unlock Delay Report - Existing Leads",
        "subtitle": "pre_api_push_flag = 'Existing' \u00b7 from 2026-07-01",
        "sql": _unlock_existing_query(),
    },
}


# ---------------------------------------------------------------------------
# Calling reports. Both scripts originally ended with a SECOND, separate
# SELECT after the main aggregate table (raw per-lead rows for Query 1;
# a raw per-call flag dump for Query 2). Our fetch helper only ever reads
# the FIRST result-returning statement (see db.run_query_get_rows), so
# those trailing statements were dropped here as dead code - they were
# never going to reach the app. Everything up to and including the
# aggregate table is unchanged.
#
# One naming fix in Query 2: two columns were both aliased
# EVER_CONNECTED_Follow. Since rows are mapped to {column_name: value}
# dicts, the second value would silently overwrite the first, losing
# data. Renamed the second (the _movement version) to
# EVER_CONNECTED_Follow_MOV - alias only, the calculation itself is
# untouched.
# ---------------------------------------------------------------------------
QUERY_CALLING_EXISTING_NULL = """
SET NOCOUNT ON;

DROP TABLE IF EXISTS #MM;
    SELECT
        lead_id,
        lead_created_at,
        signed_up,
		current_unlock_rejection_reason ,
		unlocked_at_bfr_lead,
		unlocked_amt_br_lead,
        pre_api_push_flag,
        hit_time
	INTO #MM
    FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
    WHERE hit_time >= DATEADD(DAY, -30,CAST(GETDATE() AS DATE))
	AND pre_api_push_flag <> 'Non-Existing'
	  AND current_unlock_rejection_reason IS NULL
      AND unlocked_at_bfr_lead IS NOT NULL AND DATEDIFF(DAY, unlocked_at_bfr_lead, lead_created_at) <= 100 AND unlocked_amt_br_lead >= '10000';

DROP TABLE IF EXISTS #MM_TODAY;
    SELECT
        lead_id,
        lead_created_at,
        signed_up,
        TRY_CAST(applied_date AS DATE) AS applied_date,
		current_unlock_rejection_reason ,
        unlocked_date,
        approved_date,
        agreement_signed_date,
        loan_disbursed_date,
		unlocked_at_bfr_lead,
        loan_amount,
        pre_api_push_flag,
        hit_time,
			expiry
	INTO #MM_TODAY
    FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
    WHERE hit_time >= cast(getdate() as date) --DATEADD(DAY, -30, CAST(GETDATE() AS DATE))
      AND pre_api_push_flag <> 'Non-Existing'
AND  DATEDIFF(DAY, unlocked_at_bfr_lead, lead_created_at) <= 100 AND unlocked_amt_br_lead >= '10000';

DROP TABLE IF EXISTS #COMMON;

SELECT
    a.*,
	b.current_unlock_rejection_reason as rejection_reason,
    b.unlocked_date,
	b.expiry,
    b.applied_date,
    b.approved_date,
    b.agreement_signed_date,
    b.loan_disbursed_date,
    b.loan_amount,
    b.hit_time AS Today_Hit_Time
INTO #COMMON
FROM #MM a
INNER JOIN #MM_TODAY b
    ON a.lead_id = b.lead_id;

DROP TABLE IF EXISTS #workable_1
SELECT *
INTO #workable_1
FROM #COMMON A
WHERE DATEDIFF(
        DAY,
        TRY_CAST(A.lead_created_at AS DATE),
        TRY_CAST(A.expiry AS DATE)
      ) = 30;



drop table if exists #workable2,#workable3
select a.*,mobile into #workable2 from 
#workable_1 a left join  [MIS].[dbo].[olyv_lead_id] b with(nolock)  on a.lead_id=b.leadid

DROP TABLE IF EXISTS #workable2_dedup;

WITH cte AS
(
    SELECT *,
           ROW_NUMBER() OVER
           (
               PARTITION BY lead_id
               ORDER BY  hit_time DESC
           ) AS rn
    FROM #workable2
)
SELECT *
INTO #workable2_dedup
FROM cte
WHERE rn = 1;
 
 
DROP TABLE IF EXISTS #leads

-- STEP 2: Extract lead_created_at for joining
SELECT
mobile AS phone_number,

*

INTO #leads

FROM #workable2_dedup;

 
 
 
DROP TABLE IF EXISTS #DISP

-- STEP 3: Combine interaction data from Runo and Dialer

SELECT *, ROW_NUMBER() OVER (PARTITION BY Phone ORDER BY Interaction_Date) AS rn_1

INTO #DISP

FROM (

  SELECT

    disposition_name AS [Status1],

    Status,

    RIGHT(client_number, 10) AS Phone,

    end_stamp AS Interaction_Date,

    campaign_name AS Company_Name,

    notes,

    agent_name,

    'dialer' AS call_tag,

    Hangup_Cause,
	Answered_Seconds,

    End_Stamp

  FROM RUNO.dbo.Dialer_CDR_NonDND WITH (NOLOCK)

  WHERE Campaign_Name IN ('Olyv Existing 50')
   
    AND TRY_CAST(end_stamp AS DATE) >= DATEADD(DAY, -30, GETDATE()) AND TRY_CAST(end_stamp AS DATE) < CAST(GETDATE() AS DATE)

) disp;

-- STEP 4: Keep only interactions after lead_created_at

DROP TABLE IF EXISTS #PostLeadInteractions

SELECT

  *

INTO #PostLeadInteractions

FROM #DISP d

LEFT JOIN #leads l

  ON CAST(d.Phone AS VARCHAR(10)) = CAST(l.phone_number AS VARCHAR(10))

WHERE TRY_CAST(d.Interaction_Date AS DATE) >= l.lead_created_at;

DROP TABLE IF EXISTS #AttemptsPostLead

-- STEP 6: Count all post-lead attempts separately for Dialer and Runo

SELECT 

  Phone,

  SUM(CASE WHEN call_tag = 'dialer' THEN 1 ELSE 0 END) AS dialer_attempts_after_lead,

  SUM(CASE WHEN call_tag = 'runo' THEN 1 ELSE 0 END) AS runo_attempts_after_lead

INTO #AttemptsPostLead
FROM #PostLeadInteractions
GROUP BY Phone;

DROP TABLE IF EXISTS #temp8;

SELECT

    l.*,
    p.Status1,
    p.Status,
    p.Phone,
    p.Interaction_Date,
    p.Company_Name,
    p.notes,
    p.agent_name,
    p.call_tag,
    p.Hangup_Cause,
	p.Answered_Seconds,
    p.End_Stamp,
ISNULL(apl.dialer_attempts_after_lead, 0) AS dialer_attempts_after_lead,
    ISNULL(apl.runo_attempts_after_lead, 0) AS runo_attempts_after_lead,
    ISNULL(apl.dialer_attempts_after_lead + apl.runo_attempts_after_lead, 0) AS total_attempts_after_lead
INTO #temp8
FROM #leads l
LEFT JOIN #PostLeadInteractions p
    ON l.phone_number = p.Phone
LEFT JOIN #AttemptsPostLead apl ON l.phone_number = apl.Phone;

---------------------------------------

DROP TABLE IF EXISTS #temp12;

WITH FirstInteraction AS (
    SELECT *,
           ROW_NUMBER() OVER (
               PARTITION BY Phone 
               ORDER BY Interaction_Date ASC
           ) AS rn_2
    FROM #PostLeadInteractions
WHERE Status='Answered'
)
SELECT
    l.*,
    p.Status1,
    p.Status,
    p.Phone,
    p.Interaction_Date,
    p.Company_Name,
	p.Answered_Seconds,
    p.notes,
    p.agent_name,
    p.call_tag,
    p.Hangup_Cause,
    p.End_Stamp,
    ISNULL(apl.dialer_attempts_after_lead, 0) AS dialer_attempts_after_lead,
    ISNULL(apl.runo_attempts_after_lead, 0) AS runo_attempts_after_lead,
    ISNULL(apl.dialer_attempts_after_lead + apl.runo_attempts_after_lead, 0) AS total_attempts_after_lead
INTO #temp12
FROM #leads l
LEFT JOIN FirstInteraction p
    ON l.phone_number = p.Phone
    AND p.rn_2 = 1   -- only first interaction
LEFT JOIN #AttemptsPostLead apl 
    ON l.phone_number = apl.Phone;

DROP TABLE IF EXISTS #temp10
 
SELECT

    TRY_CAST(lead_created_at AS DATE) AS lead_created_at,
    COUNT(DISTINCT  phone_number)    AS leads,
    COUNT(DISTINCT CASE WHEN TRY_CAST(Interaction_date AS DATE) IS NOT NULL THEN phone_number END) AS lead_called,
	COUNT(DISTINCT CASE WHEN TRY_CAST(w.Interaction_Date AS DATE) IS NOT NULL AND Hangup_Cause='88' THEN phone_number END) AS DND_CALL,
    COUNT(DISTINCT CASE WHEN Status = 'answered' THEN phone_number END) AS CONNECTED,
    COUNT(DISTINCT CASE WHEN Status1 IN (

        'App Start','Interested','App Complete','Stuck in Process',

        'Customer Goal Complete'

    ) AND Status = 'answered' THEN phone_number END) AS Ever_connected_Intersted,
	COUNT(DISTINCT CASE WHEN Status1 IN (
        'Follow Up'
    ) AND  Status = 'answered' THEN phone_number END) AS Ever_connected_followup,
	COUNT(DISTINCT CASE WHEN Status1 IN (
        'Follow Up'
    ) AND Answered_Seconds>='150' AND  Status = 'answered' THEN phone_number END) AS Ever_connected_followup_150,

COUNT(DISTINCT CASE WHEN Status1 IN (
        'App Start','Interested','App Complete','Stuck in Process',
        'Customer Goal Complete'
    ) AND Status = 'answered' AND (x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE) OR (w.rejection_reason IS NOT NULL))  THEN phone_number END) AS Ever_connected_Intersted_movement,
COUNT(DISTINCT CASE WHEN Status1 IN (
        'App Start','Interested','App Complete','Stuck in Process',
        'Customer Goal Complete'
    ) AND Status = 'answered' AND (w.applied_date >= try_cast(w.Interaction_date AS DATE))  THEN phone_number END) AS Ever_connected_Intersted_applied,
COUNT(DISTINCT CASE WHEN Status1 IN (
        'App Start','Interested','App Complete','Stuck in Process',
        'Customer Goal Complete'
    ) AND Status = 'answered' AND (w.rejection_reason <> 'Unlocked' AND w.rejection_reason IS NOT NULL)  THEN phone_number END) AS Ever_connected_Intersted_movement_rejected,
COUNT(DISTINCT CASE WHEN Status1 IN (
        'Follow Up'
    ) AND Status = 'answered' AND  (x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE) OR (w.rejection_reason IS NOT NULL)) THEN phone_number END) AS Ever_connected_followup_movement,
COUNT(DISTINCT CASE WHEN Status1 IN (
        'Follow Up'
    ) AND Status = 'answered' AND (w.rejection_reason <> 'Unlocked' AND w.rejection_reason IS NOT NULL) THEN phone_number END) AS Ever_connected_followup_movement_rejected,
COUNT(DISTINCT CASE WHEN Status1 IN (
        'Follow Up'
    ) AND Status = 'answered' AND (w.applied_date >= try_cast(w.Interaction_date AS DATE))  THEN phone_number END) AS Ever_connected_followup_applied,


COUNT(DISTINCT CASE WHEN Status1 IN (

        'Final Not Interested','Do Not Call'

    ) AND Status = 'answered' THEN phone_number END) AS Ever_fni,

COUNT(DISTINCT CASE WHEN Status1 IN (

        'Did Not Speak'

    ) AND Status = 'answered' THEN phone_number END) AS Ever_DNS

Into #temp10

FROM #temp8 w

CROSS APPLY

(

    SELECT MAX(dt) AS Max_Stage_Date

    FROM (VALUES
	        (unlocked_date),
            (applied_date),
            (approved_date),
            (agreement_signed_date),
            (loan_disbursed_date)
         ) v(dt)

) x

where lead_created_at IS NOT NULL 

GROUP BY try_Cast(lead_created_at as date );

SELECT * FROM #temp10 ORDER BY lead_created_at ASC
"""

QUERY_CALLING_UNLOCKED_MOVEMENT = """
SET NOCOUNT ON;

DROP TABLE IF EXISTS #daily, #mtd, #daily2, #total, #final_waterfall,#TEMP,#base;


    SELECT
        lead_id,
        lead_created_at,
        current_unlock_rejection_reason,
        signed_up,
        unlocked_date,
		unlock_amount,
        applied_date,
        approved_date,
        agreement_signed_date,
        loan_disbursed_date,
        loan_amount,
        pre_api_push_flag,
        unlocked_at_bfr_lead,
		hit_time,
        unlocked_amt_br_lead
	INTO #base
    FROM mis.dbo.mis_automation_olyv_api_pk WITH (NOLOCK)
	
	WHERE pre_api_push_flag <> 'Non-Existing'
	AND hit_time >= cast(getdate() as date)
	AND lead_created_at  BETWEEN '2026-06-01' AND '2026-08-01';

	DROP TABLE IF EXISTS #mis

    SELECT *
    INTO #mis
	from(    SELECT *,
           ROW_NUMBER() OVER
           (
               PARTITION BY lead_id
               ORDER BY loan_disbursed_date DESC
           ) AS RK
    FROM #base) pq
	WHERE RK=1






drop table if exists #workable2,#workable3
select a.*,mobile into #workable2 from 
#mis a left join  [MIS].[dbo].[olyv_lead_id] b with(nolock)  on a.lead_id=b.leadid
WHERE b.hit_time >= DATEADD(DAY, -31, GETDATE())

DROP TABLE IF EXISTS #workable2_dedup;

WITH cte AS
(
    SELECT *,
           ROW_NUMBER() OVER
           (
               PARTITION BY lead_id
               ORDER BY lead_created_at DESC
           ) AS rn
    FROM #workable2
)
SELECT *
INTO #workable2_dedup
FROM cte
WHERE rn = 1;

drop table if exists #workable3_dedup
SELECT * INTO #workable3_dedup FROM #workable2_dedup
WHERE unlocked_date IS NOT NULL
 
DROP TABLE IF EXISTS #leads

-- STEP 2: Extract lead_created_at for joining
SELECT
mobile AS phone_number,
*
INTO #leads
FROM #workable3_dedup;

 
 
 
DROP TABLE IF EXISTS #DISP

-- STEP 3: Combine interaction data from Runo and Dialer

SELECT *, ROW_NUMBER() OVER (PARTITION BY Phone ORDER BY Interaction_Date) AS rn_1

INTO #DISP

FROM (

  SELECT

    disposition_name AS [Status1],

    Status,

    RIGHT(client_number, 10) AS Phone,

    end_stamp AS Interaction_Date,

    campaign_name AS Company_Name,

    notes,

    agent_name,

    'dialer' AS call_tag,

    Hangup_Cause,

    End_Stamp

  FROM RUNO.dbo.Dialer_CDR_NonDND WITH (NOLOCK)

  WHERE Campaign_Name IN ('Olyv Movement','Olyv Unlocked')

    AND TRY_CAST(end_stamp AS DATE) >= DATEADD(DAY, -30, GETDATE())

) disp;

-- STEP 4: Keep only interactions after lead_created_at

DROP TABLE IF EXISTS #PostLeadInteractions

SELECT

  *

INTO #PostLeadInteractions

FROM #DISP d

LEFT JOIN #leads l

  ON CAST(d.Phone AS VARCHAR(10)) = CAST(l.phone_number AS VARCHAR(10))

WHERE TRY_CAST(d.Interaction_Date AS DATE) >= l.lead_created_at;

DROP TABLE IF EXISTS #AttemptsPostLead

-- STEP 6: Count all post-lead attempts separately for Dialer and Runo

SELECT 

  Phone,

  SUM(CASE WHEN call_tag = 'dialer' THEN 1 ELSE 0 END) AS dialer_attempts_after_lead,

  SUM(CASE WHEN call_tag = 'runo' THEN 1 ELSE 0 END) AS runo_attempts_after_lead

INTO #AttemptsPostLead

FROM #PostLeadInteractions

GROUP BY Phone;

DROP TABLE IF EXISTS #temp8;

SELECT

    l.*,

    p.Status1,

    p.Status,

    p.Phone,

    p.Interaction_Date,

    p.Company_Name,

    p.notes,

    p.agent_name,

    p.call_tag,

    p.Hangup_Cause,

    p.End_Stamp,

ISNULL(apl.dialer_attempts_after_lead, 0) AS dialer_attempts_after_lead,

    ISNULL(apl.runo_attempts_after_lead, 0) AS runo_attempts_after_lead,

    ISNULL(apl.dialer_attempts_after_lead + apl.runo_attempts_after_lead, 0) AS total_attempts_after_lead

INTO #temp8

FROM #leads l

LEFT JOIN #PostLeadInteractions p

    ON l.phone_number = p.Phone

LEFT JOIN #AttemptsPostLead apl ON l.phone_number = apl.Phone;

---------------------------------------

DROP TABLE IF EXISTS #temp12;

WITH FirstInteraction AS (

    SELECT *,

           ROW_NUMBER() OVER (

               PARTITION BY Phone 

               ORDER BY Interaction_Date ASC

           ) AS rn_2

    FROM #PostLeadInteractions

WHERE Status='Answered'

)

SELECT

    l.*,

    p.Status1,

    p.Status,

    p.Phone,

    p.Interaction_Date,

    p.Company_Name,

    p.notes,

    p.agent_name,

    p.call_tag,

    p.Hangup_Cause,

    p.End_Stamp,

    ISNULL(apl.dialer_attempts_after_lead, 0) AS dialer_attempts_after_lead,

    ISNULL(apl.runo_attempts_after_lead, 0) AS runo_attempts_after_lead,

    ISNULL(apl.dialer_attempts_after_lead + apl.runo_attempts_after_lead, 0) AS total_attempts_after_lead

INTO #temp12

FROM #leads l

LEFT JOIN FirstInteraction p

    ON l.phone_number = p.Phone

    AND p.rn_2 = 1   -- only first interaction

LEFT JOIN #AttemptsPostLead apl 

    ON l.phone_number = apl.Phone;

DROP TABLE IF EXISTS #temp10
 
SELECT

    TRY_CAST(lead_created_at AS DATE) AS lead_created_at,

    COUNT(DISTINCT  phone_number)    AS leads,
	 
	COUNT(DISTINCT CASE WHEN TRY_CAST(w.Interaction_Date AS DATE) IS NOT NULL AND Hangup_Cause='88' THEN phone_number END) AS DND_CALL,

COUNT(DISTINCT CASE WHEN current_unlock_rejection_reason!='Unlocked' THEN phone_number END) AS rejected_no,

    COUNT(DISTINCT CASE WHEN TRY_CAST(Interaction_date AS DATE) IS NOT NULL THEN phone_number END) AS lead_called,

    COUNT(DISTINCT CASE WHEN Status = 'answered' THEN phone_number END) AS CONNECTED,

    COUNT(DISTINCT CASE WHEN Status1 IN (

        'App Start','Interested','App Complete','Stuck in Process',

        'Customer Goal Complete'

    ) AND Status = 'answered' THEN phone_number END) AS Ever_connected_Intersted,
	COUNT(DISTINCT CASE WHEN Status1 IN (

        'Follow Up'

    ) AND Status = 'answered' THEN phone_number END) AS Ever_connected_followup,

COUNT(DISTINCT CASE WHEN Status1 IN (

        'App Start','Interested','App Complete','Stuck in Process',

        'Customer Goal Complete'

    ) AND Status = 'answered' AND x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE)  THEN phone_number END) AS Ever_connected_Intersted_movement,
COUNT(DISTINCT CASE WHEN Status1 IN (

        'Follow Up'

    ) AND Status = 'answered' AND x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE)  THEN phone_number END) AS Ever_connected_followup_movement,

COUNT(DISTINCT CASE WHEN Status1 IN (

        'Final Not Interested','Do Not Call'

    ) AND Status = 'answered' THEN phone_number END) AS Ever_fni,

COUNT(DISTINCT CASE WHEN Status1 IN (

        'Did Not Speak'

    ) AND Status = 'answered' THEN phone_number END) AS Ever_DNS

Into #temp10

FROM #temp8 w

CROSS APPLY

(

    SELECT MAX(dt) AS Max_Stage_Date

    FROM (VALUES

            (applied_date),

            (approved_date),

            (agreement_signed_date),

            (loan_disbursed_date)

         ) v(dt)

) x

where lead_created_at IS NOT NULL 

GROUP BY try_Cast(lead_created_at as date );
 
 
DROP TABLE IF EXISTS #temp9;
 
SELECT

    TRY_CAST(w.lead_created_at AS DATE) AS lead_created_at,

COUNT(DISTINCT CASE WHEN try_cast(w.Interaction_date AS DATE) IS NOT NULL

         AND w.status='answered' AND Status1 IN (

        'App Start','Interested','App Complete','Stuck in Process',

        'Customer Goal Complete'

    ) AND Status = 'answered' AND (x.Max_Stage_Date IS NULL OR x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE)) THEN phone_number END) AS First_call_Intersted,
COUNT(DISTINCT CASE WHEN try_cast(w.Interaction_date AS DATE) IS NOT NULL

         AND w.status='answered' AND Status1 IN (
'Follow Up'
    ) AND Status = 'answered' AND (x.Max_Stage_Date IS NULL OR x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE)) THEN phone_number END) AS First_call_followup,

COUNT(DISTINCT CASE WHEN try_cast(w.Interaction_date AS DATE) IS NOT NULL

         AND w.status='answered' AND Status1 IN (

        'App Start','Interested','App Complete','Stuck in Process',

        'Customer Goal Complete'

    ) AND Status = 'answered' AND x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE) THEN phone_number END) AS First_call_Intersted_movement,
COUNT(DISTINCT CASE WHEN try_cast(w.Interaction_date AS DATE) IS NOT NULL

         AND w.status='answered' AND Status1 IN (
        'Follow Up'
    ) AND Status = 'answered' AND x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE) THEN phone_number END) AS First_call_followup_movement,
COUNT(DISTINCT CASE WHEN try_cast(w.Interaction_date AS DATE) IS NOT NULL

         AND w.status='answered' AND  Status1 IN (

        'Final Not Interested','Do Not Call'

    ) AND Status = 'answered' AND (x.Max_Stage_Date IS NULL OR x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE)) THEN phone_number END) AS First_call_fni,

COUNT(DISTINCT CASE WHEN try_cast(w.Interaction_date AS DATE) IS NOT NULL

         AND w.status='answered' AND  Status1 IN (

        'Final Not Interested','Do Not Call'

    ) AND Status = 'answered' AND x.Max_Stage_Date >= try_cast(w.Interaction_date AS DATE)  THEN phone_number END) AS First_call_fni_movement
 
INTO #temp9

FROM #temp12 w

CROSS APPLY

(

    SELECT MAX(dt) AS Max_Stage_Date

    FROM (VALUES

            (applied_date),

            (approved_date),

            (agreement_signed_date),

            (loan_disbursed_date)

         ) v(dt)

) x

where lead_created_at IS NOT NULL 

GROUP BY TRY_CAST(w.lead_created_at AS DATE);
 
DROP TABLE IF EXISTS #temp11
Select a.lead_created_at,a.leads,a.DND_CALL,a.rejected_no,a.lead_called,a.CONNECTED,a.Ever_connected_Intersted,
a.Ever_connected_Intersted_movement,a.Ever_connected_Followup,a.Ever_connected_followup_movement,
a.Ever_fni,a.Ever_DNS,t.First_call_Intersted,t.First_call_Intersted_movement,t.First_call_followup,
t.First_call_followup_movement,t.First_call_fni,t.First_call_fni_movement
INTO #temp11 from #temp9 t
Left join #temp10 a ON a.lead_created_at = t.lead_created_at
WHERE a.lead_created_at IS NOT NULL


SELECT
    A.lead_created_at,
    A.leads,
	A.DND_CALL,
	A.rejected_no,
    A.lead_called,
    A.CONNECTED,
    A.Ever_connected_Intersted,
	A.Ever_connected_Interested_movement,
	A.Ever_connected_Followup,
	A.Ever_connected_followup_movement,
	A.First_call_Intersted,
	A.First_call_Intersted_movement,
	A.First_call_followup,
	A.First_call_followup_movement,
	A.First_call_fni,
	A.First_call_fni_movement,
    A.Ever_fni,
	A.Ever_DNS,
	CASE
        WHEN A.leads > 0 THEN
            FORMAT(
                CAST(A.lead_called AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.leads AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS leads_called_P,
    CASE
        WHEN A.leads > 0 THEN
            FORMAT(
                CAST(A.CONNECTED AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.lead_called AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS CONNECTED_P,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.First_call_Intersted AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.CONNECTED AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS FIRST_CONNECTED_INT,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.First_call_Intersted_movement AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.First_call_Intersted AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS FIRST_CONNECTED_INT_APP,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.First_call_followup AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.CONNECTED AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS FIRST_CONNECTED_Follow,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.First_call_followup_movement AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.First_call_followup AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS FIRST_CONNECTED_Follow_APP,
    CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.Ever_connected_Intersted AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.CONNECTED AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS EVER_CONNECTED_INT,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.Ever_connected_Interested_movement AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.Ever_connected_Intersted AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS EVER_CONNECTED_INT_APP,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.Ever_connected_Followup AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.CONNECTED AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS EVER_CONNECTED_Follow,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.Ever_connected_followup_movement AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.Ever_connected_Followup AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS EVER_CONNECTED_Follow_MOV,
	CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.First_call_fni AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.CONNECTED AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS FIRST_CONNECTED_FNI,
    CASE
        WHEN A.CONNECTED > 0 THEN
            FORMAT(
                CAST(A.Ever_fni AS DECIMAL(18,2)) * 100
                / NULLIF(CAST(A.CONNECTED AS DECIMAL(18,2)), 0),
                'N2'
            ) + '%'
        ELSE '0.00%'
    END AS EVER_CONNECTED_FNI

FROM (
    SELECT
        CAST(lead_created_at AS NVARCHAR(20)) AS lead_created_at,
        CAST(leads AS BIGINT) AS leads,
		CAST(DND_CALL AS BIGINT) AS DND_CALL,
		CAST(rejected_no AS BIGINT) AS rejected_no,
        CAST(lead_called AS BIGINT) AS lead_called,
        CAST(CONNECTED AS BIGINT) AS CONNECTED,
        CAST(Ever_connected_Intersted AS BIGINT) AS Ever_connected_Intersted,
		CAST(Ever_connected_Intersted_movement AS BIGINT) AS Ever_connected_Interested_movement,
		CAST(Ever_connected_Followup AS BIGINT) AS Ever_connected_Followup,
	    CAST(Ever_connected_followup_movement AS BIGINT) AS Ever_connected_followup_movement,
		CAST(First_call_Intersted AS BIGINT) AS First_call_Intersted,
		CAST(First_call_Intersted_movement AS BIGINT) AS First_call_Intersted_movement,
		CAST(First_call_followup AS BIGINT) AS First_call_followup,
	    CAST(First_call_followup_movement AS BIGINT) AS First_call_followup_movement,
		CAST(First_call_fni AS BIGINT) AS First_call_fni,
		CAST(First_call_fni_movement AS BIGINT) AS First_call_fni_movement,
		CAST(Ever_fni AS BIGINT) AS Ever_fni,
		CAST(Ever_DNS AS BIGINT) AS Ever_DNS,
        1 AS sort_order
    FROM #temp11
	
    UNION ALL

    SELECT  
        'GRAND TOTAL',
        SUM(CAST(leads AS BIGINT)),
		SUM(CAST(DND_CALL AS BIGINT)),
		SUM(CAST(rejected_no AS BIGINT)),
        SUM(CAST(lead_called AS BIGINT)),
        SUM(CAST(CONNECTED AS BIGINT)),
        SUM(CAST(Ever_connected_Intersted AS BIGINT)),
		SUM(CAST(Ever_connected_Intersted_movement AS BIGINT)),
		SUM(CAST(Ever_connected_Followup AS BIGINT)) ,
	    SUM(CAST(Ever_connected_followup_movement AS BIGINT)),
        
		SUM(CAST(First_call_Intersted AS BIGINT)),
		SUM(CAST(First_call_Intersted_movement AS BIGINT)),
		SUM(CAST(First_call_followup AS BIGINT)),
	    SUM(CAST(First_call_followup_movement AS BIGINT)),
		SUM(CAST(First_call_fni AS BIGINT)),
		SUM(CAST(First_call_fni_movement AS BIGINT)),
		SUM(CAST(Ever_fni AS BIGINT)),
		SUM(CAST(Ever_DNS AS BIGINT)),
        2 AS sort_order
    FROM #temp11
) A

ORDER BY
    A.sort_order,
    TRY_CAST(A.lead_created_at AS DATE);
"""


# ---------------------------------------------------------------------------
# Calling Report (per campaign, all campaigns supported via a parameter -
# same DECLARE pattern used by DISPOSITION_QUERY, added here rather than a
# literal WHERE Campaign_Name = '' so it works for whichever campaign is
# selected in the UI). Unchanged otherwise.
#
# NOTE: MONTH(...) = 7 is hardcoded exactly as supplied - this only reflects
# July data. It will silently return nothing once August starts. Flagged in
# README; say the word if you want it swapped for the current month instead.
# ---------------------------------------------------------------------------
QUERY_CALLING_REPORT = """
SET NOCOUNT ON;

DECLARE @Campaign_Name NVARCHAR(255) = ?;

DROP TABLE IF EXISTS #calling;
SELECT
    TRY_CAST(End_Stamp AS DATE) AS [date],
    COUNT(DISTINCT CASE WHEN Agent_Name <> 'None' THEN Agent_Name END) AS Agent_Count,
    COUNT(Client_Number) AS Attempt,
    COUNT(DISTINCT Client_Number) AS UNQ_Attempt,
    COUNT(CASE WHEN Answered_seconds > 0 THEN Client_Number END) AS Connected,
    COUNT(DISTINCT CASE WHEN Answered_seconds > 0 THEN Client_Number END) AS UNQ_Connected,
    COUNT(CASE
            WHEN Disposition_Name NOT LIKE 'Did Not Speak%'
             AND Answered_seconds > 0
            THEN Client_Number
        END) AS True_Connected,
    SUM(CASE WHEN Answered_seconds > 0 THEN Answered_seconds ELSE 0 END) AS AVG_TIME,
    COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'Interested%' THEN Client_Number END) AS INT,
    COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'follow up%' THEN Client_Number END) AS follow_up,
    COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'App Start%' THEN Client_Number END) AS App_Start,
    COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'App Complete%' THEN Client_Number END) AS App_Complete,
    COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'Final Not Interested%' THEN Client_Number END) AS FNI,
    COUNT(CASE WHEN Disposition_Name LIKE 'Did Not Speak%' THEN Client_Number END) AS DNS,
    COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'Did Not Speak%' THEN Client_Number END) AS UNQ_DNS,
    COUNT(DISTINCT CASE WHEN Hangup_Cause = '88' THEN Client_Number END) AS UNQ_DND,
    -- Per Agent Metrics
    CAST(COUNT(Client_Number) * 1.0 /
        NULLIF(COUNT(DISTINCT CASE WHEN Agent_Name <> 'None' THEN Agent_Name END),0)
        AS DECIMAL(10,2)) AS Per_agent_attempt,
    CAST(COUNT(DISTINCT Client_Number) * 1.0 /
        NULLIF(COUNT(DISTINCT CASE WHEN Agent_Name <> 'None' THEN Agent_Name END),0)
        AS DECIMAL(10,2)) AS Per_agent_attempt_unique,
    CAST(COUNT(CASE WHEN Answered_seconds > 0 THEN Client_Number END) * 1.0 /
        NULLIF(COUNT(DISTINCT CASE WHEN Agent_Name <> 'None' THEN Agent_Name END),0)
        AS DECIMAL(10,2)) AS Per_agent_Connected,
    CAST(COUNT(DISTINCT CASE WHEN Answered_seconds > 0 THEN Client_Number END) * 1.0 /
        NULLIF(COUNT(DISTINCT CASE WHEN Agent_Name <> 'None' THEN Agent_Name END),0)
        AS DECIMAL(10,2)) AS Per_agent_unique_Connected,
	    -- Conversion %
    CAST(
        COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'Interested%' THEN Client_Number END) * 100.0
        / NULLIF(COUNT(DISTINCT CASE WHEN Answered_seconds > 0 THEN Client_Number END), 0)
        AS DECIMAL(10,2)
    ) AS INT_PCT,
    CAST(
        COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'follow up%' THEN Client_Number END) * 100.0
        / NULLIF(COUNT(DISTINCT CASE WHEN Answered_seconds > 0 THEN Client_Number END), 0)
        AS DECIMAL(10,2)
    ) AS FOLLOWUP_PCT,
    CAST(
        COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'Final Not Interested%' THEN Client_Number END) * 100.0
        / NULLIF(COUNT(DISTINCT CASE WHEN Answered_seconds > 0 THEN Client_Number END), 0)
        AS DECIMAL(10,2)
    ) AS FNI_PCT,
    CAST(
        COUNT(DISTINCT CASE WHEN Disposition_Name LIKE 'Did Not Speak%' THEN Client_Number END) * 100.0
        / NULLIF(COUNT(DISTINCT Client_Number), 0)
        AS DECIMAL(10,2)
    ) AS DNS_PCT
INTO #calling
FROM RUNO.dbo.Dialer_CDR_NonDND WITH (NOLOCK)
WHERE Campaign_Name = @Campaign_Name
  AND MONTH(TRY_CAST(End_Stamp AS DATE)) = 7
GROUP BY TRY_CAST(End_Stamp AS DATE);
SELECT *
FROM #calling
ORDER BY [date];
"""
