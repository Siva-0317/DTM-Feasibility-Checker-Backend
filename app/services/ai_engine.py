import logging
import httpx
import re
from datetime import datetime, timezone
from typing import Dict, Any

from app.models.dtm_result import DTMReport
from app.config import Settings

logger = logging.getLogger(__name__)

def build_remediation_prompt(report: DTMReport) -> str:
    system_prompt = (
        "You are a senior BIW (Body-in-White) manufacturing engineer at an automotive OEM. "
        "You specialize in door hemming, stamping, and panel joining processes. "
        "You are reviewing a DTM (Design-to-Manufacturing) compliance report and must provide "
        "precise, actionable engineering fix advice."
    )
    
    failed_rules = [r for r in report.rules if r.status == "FAIL"]
    
    user_prompt = f"Door type: {report.door_type}\nOverall status: {report.overall_status}\n\n"
    if not failed_rules:
        user_prompt += "No rules failed. Please confirm the design is ready for manufacturing."
    else:
        user_prompt += f"FAILED RULES ({len(failed_rules)} total - address EVERY single one):\n"
        for r in failed_rules:
            coords_list = r.defect_coordinates[:4]
            coords = ", ".join([f"({c[0]:.2f}, {c[1]:.2f}, {c[2]:.2f})" for c in coords_list])
            if len(r.defect_coordinates) > 4:
                coords += f", ... (+{len(r.defect_coordinates) - 4} more)"
            user_prompt += (
                f"- Rule {r.rule_id}: {r.rule_name}\n"
                f"  Measured: {r.measured_value} {r.unit} (Threshold: {r.threshold} {r.unit})\n"
                f"  Severity: {r.severity}\n"
            )
            feature_details = []
            fail_ips = [ip for ip in r.inspection_points if ip.status == "FAIL"]
            for ip in fail_ips[:6]:
                feature_details.append(f"    * Feature: {ip.feature_name} (Zone: {ip.zone}) -> {ip.label} at ({ip.location[0]:.1f}, {ip.location[1]:.1f}, {ip.location[2]:.1f})")
            if len(fail_ips) > 6:
                feature_details.append(f"    * ... (+{len(fail_ips) - 6} additional failing points)")
            if feature_details:
                user_prompt += "  Identified Features:\n" + "\n".join(feature_details) + "\n"
            user_prompt += f"  Coordinates: [{coords}]\n\n"
        
        user_prompt += (
            "For EACH failed rule above, provide a concise, complete section with:\n"
            "1. Root cause analysis.\n"
            "2. Specific fix steps in CATIA V5 / SolidWorks (describe CAD surface/flange/fillet/hole operations directly; do NOT write C/Python/macro programming code).\n"
            "3. Tooling implications.\n"
            "4. Estimated rework risk level (LOW/MEDIUM/HIGH).\n"
            "Keep each rule concise so ALL failed rules are completely covered without truncation.\n"
        )
        
    return {"system": system_prompt, "user": user_prompt}

def fallback_response(report: DTMReport) -> str:
    failed_rules = [r for r in report.rules if r.status == "FAIL"]
    if not failed_rules:
        return "No failures detected. The design is compliant."
        
    advice = "AUTOMATED FALLBACK REMEDIATION ADVICE\n\n"
    for r in failed_rules:
        advice += f"Rule: {r.rule_name} (Severity: {r.severity})\n"
        if "Corner Fillet" in r.rule_name:
            advice += "Fix: Modify the die punch radius in the stamping tool to achieve the minimum required radius.\n"
        elif "Hem Flange Width" in r.rule_name or "Flange Extent" in r.rule_name:
            advice += "Fix: Adjust the flange trim line in the CAD model to ensure proper flange extent limits.\n"
        elif "Gap" in r.rule_name or "Interface" in r.rule_name or "Clearance" in r.rule_name:
            advice += "Fix: Adjust panel offset surfaces in CAD to satisfy gap and clearance requirements.\n"
        else:
            advice += "Fix: Review the CAD geometry in this region against standard BIW design guidelines.\n"
        advice += "\n"
        
    advice += "Tooling Implications: Moderate tooling update required.\nRisk Level: MEDIUM\n"
    return advice

async def call_lm_studio_api(prompt: Dict[str, str], config: Settings, report: DTMReport) -> str:
    headers = {
        "Content-Type": "application/json"
    }
    
    messages = [
        {"role": "system", "content": prompt["system"]},
        {"role": "user", "content": prompt["user"]}
    ]
    
    try:
        # timeout is 300 seconds for slow local models
        async with httpx.AsyncClient(timeout=300.0) as client:
            full_content = ""
            for attempt in range(3):
                payload = {
                    "model": "local-model",
                    "messages": messages,
                    "temperature": 0.6,
                    "max_tokens": 2500,
                    "stream": False
                }
                response = await client.post(config.lmstudio_model_url, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
                
                if "choices" in data and len(data["choices"]) > 0:
                    choice = data["choices"][0]
                    msg = choice["message"]
                    chunk = msg.get("content")
                    if chunk is None:
                        reasoning = msg.get("reasoning_content")
                        if reasoning and not full_content:
                            return reasoning.strip()
                        if full_content:
                            break
                        logger.error(f"LM Studio API Error: returned null content. Raw: {data}")
                        return fallback_response(report)
                    
                    full_content += chunk
                    finish_reason = choice.get("finish_reason")
                    if finish_reason == "length" and attempt < 2:
                        messages = messages + [
                            {"role": "assistant", "content": chunk},
                            {"role": "user", "content": "Continue seamlessly from the exact word you stopped at and finish all remaining failed rules completely."}
                        ]
                        continue
                    break
                elif "error" in data:
                    logger.error(f"LM Studio API Error: {data['error']}")
                    return fallback_response(report)
                else:
                    return str(data)
            
            content = full_content.strip()
            # Local reasoning models often swallow the opening <think> tag, so we split by the closing tag
            if "</think>" in content:
                content = content.split("</think>")[-1].strip()
            else:
                content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
            
            # Also strip raw <think> tags if they are dangling at the end
            content = content.replace("<think>", "").strip()
            return content
    except Exception as e:
        import traceback
        logger.error(f"Failed to call LM Studio Inference API: {e}\n{traceback.format_exc()}")
        return fallback_response(report)

async def generate_remediation_report(report: DTMReport, config: Settings) -> Dict[str, Any]:
    prompt = build_remediation_prompt(report)
    
    ai_advice = await call_lm_studio_api(prompt, config, report)
    
    failed_rules = [r for r in report.rules if r.status == "FAIL"]
    summary = [{"rule": r.rule_name, "fix_priority": r.severity} for r in failed_rules]
    
    return {
        "job_id": report.job_id,
        "ai_advice": ai_advice,
        "failed_rules_summary": summary,
        "generated_at": datetime.now(timezone.utc).isoformat()
    }
