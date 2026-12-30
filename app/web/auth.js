/* Same-origin session gateway. Supabase tokens never enter browser storage. */
(() => {
  'use strict';
  const nativeFetch=window.fetch.bind(window);
  let renewing;
  async function session(){const response=await nativeFetch('/v1/auth/session',{cache:'no-store'});if(!response.ok)throw new Error('Sign-in service unavailable. Please retry.');return response.json();}
  function loginScreen(){document.documentElement.classList.add('auth-required');document.getElementById('auth-panel').hidden=false;document.getElementById('auth-email').focus();}
  function enter(user){document.documentElement.classList.remove('auth-required');document.getElementById('auth-panel').hidden=true;document.getElementById('auth-email-label').textContent=user.email||'Signed in';document.getElementById('auth-account').hidden=false;document.querySelector('.workspace-switch strong').textContent='My private workspace';document.querySelector('.profile strong').textContent=user.email||'DOC.ai member';document.querySelector('.profile small').textContent='Private account';document.querySelector('.privacy small').textContent='Your private library';document.querySelector('.dialog-footer>span').lastChild.textContent='Private to your account.';}
  let unlock;
  const authenticated=new Promise(resolve=>{unlock=resolve;});
  window.DOCAuth={ready:(async()=>{
    try{
      const response=await nativeFetch('/v1/auth/config',{cache:'no-store'});if(!response.ok)throw new Error('Unable to check sign-in configuration.');const config=await response.json();
      if(!config.enabled)return;
      window.fetch=async(input,options)=>{const url=new URL(typeof input==='string'?input:input.url,location.href);let response=await nativeFetch(input,options);if(url.origin===location.origin&&url.pathname.startsWith('/v1/')&&!url.pathname.startsWith('/v1/auth/')&&response.status===401){renewing??=session().finally(()=>{renewing=null;});const user=await renewing;if(user.authenticated)response=await nativeFetch(input,options);else{loginScreen();throw new Error('Your session expired. Sign in again.');}}return response;};
      const user=await session();if(user.authenticated){enter(user);return;}
      loginScreen();await authenticated;
    }catch(error){document.documentElement.classList.add('auth-required');document.getElementById('auth-panel').hidden=false;document.getElementById('auth-message').textContent=error.message;}
  })()};
  document.addEventListener('DOMContentLoaded',()=>{
    document.getElementById('auth-form').addEventListener('submit',async event=>{
      event.preventDefault();const action=event.submitter?.value==='signup'?'signup':'login';const message=document.getElementById('auth-message');const buttons=[...document.querySelectorAll('#auth-form button')];buttons.forEach(button=>{button.disabled=true;});
      try{const response=await nativeFetch('/v1/auth/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:document.getElementById('auth-email').value.trim(),password:document.getElementById('auth-password').value})});const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Unable to sign in. Check your details.');document.getElementById('auth-password').value='';if(data.authenticated){enter(data);unlock();location.reload();}else message.textContent=data.message||'Confirm your email, then sign in.';}catch(error){message.textContent=error.message;}finally{buttons.forEach(button=>{button.disabled=false;});}
    });
    document.getElementById('auth-signout').addEventListener('click',async()=>{try{const response=await nativeFetch('/v1/auth/logout',{method:'POST'});if(!response.ok)throw new Error('Could not sign out. Please retry.');location.reload();}catch(error){document.getElementById('auth-email-label').textContent=error.message;}});
  });
})();
