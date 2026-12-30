"""QA 단위 테스트용 샘플 HTML (정상 / 오류 / 모바일 넘침)."""

GOOD_HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>글자수 세기 — 공백 포함·제외 바로 계산</title>
<meta name="description" content="문장을 붙여넣으면 공백 포함 글자수, 공백 제외 글자수, 단어 수를 바로 계산해 주는 무료 글자수 세기 도구입니다.">
<meta name="theme-color" content="#f4ecdf">
<style>
*{box-sizing:border-box}
body{margin:0;padding:24px 14px;background:#f7f1e6;color:#3f3226;font-family:'Malgun Gothic','Apple SD Gothic Neo',sans-serif}
main{max-width:560px;margin:0 auto;background:#fffdf8;border:1px solid #eadbc7;border-radius:18px;padding:20px}
h1{font-size:22px;margin:0 0 6px}
p{font-size:14px;color:#6b5a49;line-height:1.6}
label{display:block;font-weight:700;font-size:14px;margin:12px 0 6px}
textarea{width:100%;min-height:110px;padding:10px;border-radius:12px;border:1px solid #d9c7ae;font-size:15px;font-family:inherit}
button{margin-top:10px;width:100%;padding:12px;border-radius:12px;border:0;background:#e07b39;color:#fff;font-size:16px;font-weight:700;cursor:pointer}
.result{margin-top:14px;padding:14px;border-radius:12px;background:#fbf5ea;border:1px solid #eadbc7;font-size:16px;font-weight:700}
</style>
</head>
<body>
<main>
<h1>글자수 세기</h1>
<p>문장을 붙여넣고 버튼을 누르면 공백 포함·제외 글자수와 단어 수를 바로 계산해 드립니다. 자기소개서와 과제의 글자수 확인에 사용해 보세요. 브라우저 안에서만 계산되며 입력한 내용은 어디에도 전송되지 않습니다.</p>
<label for="text">검사할 문장</label>
<textarea id="text">안녕하세요 오늘도 화이팅입니다.</textarea>
<button id="countBtn" type="button">글자수 계산하기</button>
<div class="result" id="result" aria-live="polite">결과가 여기에 표시됩니다.</div>
</main>
<script>
(function () {
  var input = document.getElementById('text');
  var result = document.getElementById('result');
  function count() {
    var v = input.value || '';
    var noSpace = v.replace(/\\s/g, '');
    var words = v.trim() ? v.trim().split(/\\s+/).length : 0;
    result.textContent = '공백 포함 ' + v.length + '자 · 공백 제외 ' + noSpace.length + '자 · 단어 ' + words + '개';
  }
  document.getElementById('countBtn').addEventListener('click', count);
  count();
})();
</script>
</body>
</html>
"""

ERROR_HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>오류 테스트</title>
<style>body{font-family:sans-serif;padding:20px}</style>
</head>
<body>
<h1>오류가 있는 페이지</h1>
<button id="b" type="button">눌러도 아무 일 없음</button>
<script>
undefinedFunctionCall();
document.getElementById('b').addEventListener('click', function () { console.error('button error'); });
</script>
</body>
</html>
"""

OVERFLOW_HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>모바일 넘침 테스트 — 가로 스크롤 발생</title>
<meta name="description" content="390px 모바일 화면에서 고정 폭 요소 때문에 가로 스크롤이 생기는지 검사하기 위한 의도적 오류 샘플 페이지입니다.">
<style>
body{margin:0;padding:20px;font-family:sans-serif}
.wide{width:900px;background:#fee;padding:10px}
button{padding:10px 16px}
</style>
</head>
<body>
<h1>넘침 테스트</h1>
<p>아래 빨간 상자는 900px 고정 폭이라 모바일 390px 화면을 넘칩니다. 이 페이지는 검수에서 반드시 불합격해야 합니다.</p>
<div class="wide">가로로 아주 긴 상자 — 모바일에서 잘려야 정상</div>
<button id="btn" type="button">바꾸기</button>
<div id="out">대기</div>
<script>
document.getElementById('btn').addEventListener('click', function () {
  document.getElementById('out').textContent = '바뀜 ' + Date.now();
});
</script>
</body>
</html>
"""
