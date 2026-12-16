from apps.reader.models import AIDigest, AIProviderAttempt
from django.db.models import Count, Sum
for jid in (167,168):
    rows=AIProviderAttempt.objects.filter(job_id=str(jid))
    print('job',jid,'attempts',rows.count(),'tokens',rows.aggregate(s=Sum('total_tokens'))['s'], 'kinds', list(rows.values_list('job_id',flat=True))[:5])
print('all attempts for probe jobs', AIProviderAttempt.objects.filter(job_id__in=["167","168"]).count())
print('probe digests', list(AIDigest.objects.filter(user_id=30).values_list('id','status','input_kind')))
print('ledger total', AIProviderAttempt.objects.count(), AIProviderAttempt.objects.aggregate(s=Sum('total_tokens'))['s'])
