
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path

import streamlit as st
from pydantic import BaseModel

from expense_claim_agent.graph.workflow import build_claim_workflow
from expense_claim_agent.models.invoice import BillExtraction

# --------------------------------------------------
# Page configuration
# --------------------------------------------------

st.set_page_config(
    page_title="Enterprise Expense Intelligence",
    page_icon="🧾",
    layout="wide",
)

st.title("🧾 Enterprise Expense Intelligence")
st.caption("AI-powered expense claim validation and policy compliance")


# --------------------------------------------------
# Initialize workflow
# --------------------------------------------------

@st.cache_resource
def get_workflow():
    return build_claim_workflow()


workflow = get_workflow()


# --------------------------------------------------
# Employee claim submission
# --------------------------------------------------

st.header("Submit Expense Claim")

with st.form("expense_claim_form"):

    col1, col2 = st.columns(2)

    with col1:
        employee_id = st.text_input(
            "Employee ID",
            placeholder="EMP001",
        )

        employee_name = st.text_input("Employee Name")

        expense_category = st.selectbox(
            "Expense Category",
            ["Hotel", "Meals", "Travel", "Transportation", "Other"],
        )

    with col2:
        market_tier = st.selectbox(
            "Market Tier",
            [1, 2, 3],
            format_func=lambda x: {
                1: "Tier 1 – High-Cost Global",
                2: "Tier 2 – Major Business",
                3: "Tier 3 – Standard Regional",
            }[x],
        )

        nights = st.number_input(
            "Number of nights",
            min_value=1,
            value=1,
        )

        conference_hotel_block = st.checkbox(
            "Claim is for an approved conference hotel block"
        )

    invoice_file = st.file_uploader(
        "Upload employee hotel invoice / final checkout folio",
        type=["pdf", "jpg", "jpeg", "png"],
        help="Upload the employee's actual hotel bill, not the company policy PDF.",
    )

    submitted = st.form_submit_button(
        "Validate Expense Claim",
        type="primary",
    )


# --------------------------------------------------
# Submission validation
# --------------------------------------------------

if submitted:

    if not employee_id.strip():
        st.error("Please enter Employee ID.")

    elif not employee_name.strip():
        st.error("Please enter Employee Name.")

    elif invoice_file is None:
        st.error("Please upload an employee hotel invoice.")

    elif expense_category != "Hotel":
        st.warning(
            "The current backend supports hotel expense evaluation only."
        )

    else:

        invoice_path = None

        try:
            # Save uploaded invoice temporarily
            with tempfile.NamedTemporaryFile(
                delete=False,
                suffix=Path(invoice_file.name).suffix,
            ) as temp_file:

                temp_file.write(invoice_file.getvalue())
                invoice_path = temp_file.name

            # Create workflow configuration
            config = {
                "configurable": {
                    "thread_id": str(uuid.uuid4())
                }
            }

            initial_state = {
                "invoice_path": invoice_path,
                "market_tier": market_tier,
                "nights": int(nights),
                "conference_hotel_block": conference_hotel_block,
                "existing_invoices": [],
            }

            # Process claim
            with st.spinner(
                "Extracting invoice and evaluating policy..."
            ):

                result = workflow.invoke(
                    initial_state,
                    config=config,
                )

            # Check extraction result
            extracted_invoice = result.get("invoice")
            if isinstance(extracted_invoice, BillExtraction):
                invoice_model = extracted_invoice
            elif isinstance(extracted_invoice, BaseModel):
                invoice_model = BillExtraction.model_validate(
                    extracted_invoice.model_dump()
                )
            elif isinstance(extracted_invoice, Mapping):
                invoice_model = BillExtraction.model_validate(extracted_invoice)
            else:
                extracted_type = (
                    f"{type(extracted_invoice).__module__}."
                    f"{type(extracted_invoice).__qualname__}"
                )
                raise TypeError(
                    "Claim workflow returned an unsupported invoice value "
                    f"({extracted_type}); expected a Pydantic invoice model "
                    "or a mapping."
                )
            invoice = invoice_model.model_dump(mode="json")

            if not invoice or not invoice.get("vendor_name") or not invoice.get("total"):
                st.error(
                    "Invoice extraction failed or returned incomplete "
                    "transaction details. Please upload a valid hotel invoice."
                )

            else:
                st.success("Claim processing completed.")

                st.subheader("Claim Result")

                st.write("Employee:", employee_name)
                st.write("Employee ID:", employee_id)

                st.metric(
                    "Final Status",
                    result.get("final_status", "Pending"),
                )

                st.subheader("Extracted Invoice")
                st.json(invoice)

                st.subheader("Financial Validation")
                st.json(result.get("validation_issues", []))

                st.subheader("Duplicate Detection")
                st.json(result.get("duplicate_matches", []))

                st.subheader("Policy Assessment")
                st.json(result.get("policy_assessment", {}))

                st.subheader("Audit Summary")
                st.write(result.get("audit_summary", ""))

                if result.get("final_status") in (
                    "PENDING_REVIEW",
                    "HUMAN_REVIEW",
                ):
                    st.warning(
                        "Your claim requires finance team review."
                    )

        except Exception as error:
            st.error(f"Claim processing failed: {error}")

        finally:
            if invoice_path and Path(invoice_path).exists():
                Path(invoice_path).unlink()
