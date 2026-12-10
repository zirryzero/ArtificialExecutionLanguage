"""Transaction report, integer units, deterministic input.
Usage: python report.py transactions.csv
"""
import csv
import json
import sys

def max2(a,b):
    return (a if (a>b) else b)

def min2(a,b):
    return (a if (a<b) else b)

def safe_div(a,b):
    return (0 if (b==0) else (a//b))

def basis(a,b):
    return ((a*b)//10000)

def average(a,b):
    return safe_div(a,b)

def spread(a,b):
    return (b-a)

def fee_rate(a):
    return (175 if (a>50000000) else 225)

def processing_fee(a):
    return basis(a,fee_rate(a))

def fixed_fee(a):
    return (a*3)

def volume_discount(a):
    return (basis(a,500) if (a>40000) else 0)

def service_fee(a,b):
    return ((processing_fee(a)+fixed_fee(b))-volume_discount(b))

def tax(a):
    return basis(a,1900)

def decline_rate(a,b):
    return safe_div((b*10000),(a+b))

def risk_band(a):
    return (3 if (a>2000) else (2 if (a>1000) else 1))

def risk_reserve(a,b):
    return basis(a,(risk_band(b)*40))

def concentration(a,b):
    return safe_div((b*10000),max2(a,1))

def concentration_cost(a,b):
    return (basis(a,20) if (concentration(a,b)>50) else 0)

def variance_proxy(a,b):
    return safe_div((spread(a,b)*100),max2(b,1))

def quality_penalty(a,b):
    return (variance_proxy(a,b)*10)

def fraud_buffer(a,b,c):
    return (risk_reserve(a,decline_rate(b,c))+fixed_fee(c))

def refund_buffer(a):
    return basis(a,55)

def support_cost(a):
    return (a*2)

def cost_base(a,b):
    return (service_fee(a,b)+support_cost(b))

def operating_cost(a,b,c):
    return (cost_base(a,b)+fraud_buffer(a,b,c))

def total_cost(a,b,c,d,e):
    return ((operating_cost(a,b,e)+refund_buffer(a))+(concentration_cost(a,d)+quality_penalty(c,d)))

def net_income(a,b,c,d,e):
    return ((a-total_cost(a,b,c,d,e))-tax(a))

def margin(a,b,c,d,e):
    return safe_div((net_income(a,b,c,d,e)*10000),max2(a,1))

def growth_rate(a):
    return (150 if (a>2000) else (100 if (a>1000) else 50))

def forecast(a,b,c):
    return (a+basis(a,growth_rate(decline_rate(b,c))))

def reserve_floor(a,b):
    return max2(refund_buffer(a),fixed_fee(b))

def reserve_cap(a):
    return basis(a,500)

def recommended_reserve(a,b,c):
    return min2(reserve_cap(a),(reserve_floor(a,b)+fraud_buffer(a,b,c)))

def audit_score(a,b,c,d,e):
    return ((margin(a,b,c,d,e)+average(a,b))+quality_penalty(c,d))

def analyze(path):
    gross = approved = declined = 0
    low = high = None
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["status"] == "ok":
                amount = int(row["amount"])
                gross += amount
                approved += 1
                low = amount if low is None else min(low, amount)
                high = amount if high is None else max(high, amount)
            elif row["status"] == "no":
                declined += 1
    if not approved:
        raise ValueError("no approved transactions")
    values = [gross, approved, low, high, declined]
    report = {
        "average": average(values[0],values[1]),
        "service_fee": service_fee(values[0],values[1]),
        "tax": tax(values[0]),
        "decline_rate": decline_rate(values[1],values[4]),
        "total_cost": total_cost(values[0],values[1],values[2],values[3],values[4]),
        "net_income": net_income(values[0],values[1],values[2],values[3],values[4]),
        "margin": margin(values[0],values[1],values[2],values[3],values[4]),
        "forecast": forecast(values[0],values[1],values[4]),
        "recommended_reserve": recommended_reserve(values[0],values[1],values[4]),
        "audit_score": audit_score(values[0],values[1],values[2],values[3],values[4]),
    }
    report["scenario"] = sum(100*(10+2*i)+i for i in range(128))
    ledger = [{"kind": "cost", "amount": report[k]} for k in ("total_cost","tax")]
    ledger.append({"kind": "income", "amount": gross})
    report["outflow"] = sum(r["amount"] for r in ledger if r["kind"] == "cost")
    return {"inputs": values, "report": report}

if __name__ == "__main__":
    print(json.dumps(analyze(sys.argv[1]), separators=(",",":"), sort_keys=True))
