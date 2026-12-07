from .models import Company


def seha_context(request):
    if not request.user.is_authenticated:
        return {}
    companies = request.user.get_accessible_companies()
    active_company_id = request.session.get('active_company_id')
    active_company = None
    # 0 is the sentinel meaning "all companies" (no single active company)
    if active_company_id and active_company_id != 0:
        active_company = companies.filter(id=active_company_id).first()
    if active_company is None and active_company_id != 0 and companies.exists():
        active_company = companies.first()
        request.session['active_company_id'] = active_company.id
    return {
        'accessible_companies': companies,
        'active_company': active_company,
    }
